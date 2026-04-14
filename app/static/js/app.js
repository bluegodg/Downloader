const parseBtn = document.getElementById('parseBtn');
const parseRetryBtn = document.getElementById('parseRetryBtn');
const sourceEl = document.getElementById('source');
const parseStatus = document.getElementById('parseStatus');
const parseResultEl = document.getElementById('parseResult');
const downloadForm = document.getElementById('downloadForm');
const downloadBtn = document.getElementById('downloadBtn');
const downloadRetryBtn = document.getElementById('downloadRetryBtn');
const downloadStatus = document.getElementById('downloadStatus');
const downloadResultEl = document.getElementById('downloadResult');
const parameterHint = document.getElementById('parameterHint');
const qualityField = document.getElementById('qualityField');
const qualityLabel = document.getElementById('qualityLabel');
const removeWatermarkOption = document.getElementById('removeWatermarkOption');
const removeWatermarkMeta = document.getElementById('removeWatermarkMeta');
const includeCoverOption = document.getElementById('includeCoverOption');
const includeTextOption = document.getElementById('includeTextOption');
const textFormatField = document.getElementById('textFormatField');
const imageSelectionField = document.getElementById('imageSelectionField');
const imageSelectionList = document.getElementById('imageSelectionList');
const toggleAllImagesBtn = document.getElementById('toggleAllImagesBtn');

const DEFAULT_PARAMETER_HINT = '解析后会根据内容类型和资源能力自动调整参数。';
const IMAGE_RESOURCE_SELECTOR = 'input[name="selected_resource_ids"]';

let lastParsed = null;
let lastDownloadPayload = null;
let parseAttempted = false;
let downloadAttempted = false;

function setParseStatus(text, cls = 'muted') {
  parseStatus.className = `status ${cls}`;
  parseStatus.textContent = text;
}

function setDownloadStatus(text, cls = 'muted') {
  downloadStatus.className = `status ${cls}`;
  downloadStatus.textContent = text;
}

function setParameterHint(text, cls = 'muted') {
  parameterHint.className = `hint ${cls}`;
  parameterHint.textContent = text;
}

function formatFileSize(size) {
  if (!Number.isFinite(size) || size < 0) {
    return '大小未知';
  }

  if (size < 1024) {
    return `${size} B`;
  }

  const units = ['KB', 'MB', 'GB'];
  let value = size / 1024;
  let unitIndex = 0;
  while (value >= 1024 && unitIndex < units.length - 1) {
    value /= 1024;
    unitIndex += 1;
  }
  return `${value.toFixed(value >= 10 || unitIndex === 0 ? 1 : 2)} ${units[unitIndex]}`;
}

function clearDownloadResult(message = '暂无下载结果', cls = 'empty') {
  downloadResultEl.className = `result ${cls}`;
  downloadResultEl.textContent = message;
}

function normalizeDownloadUrl(rawUrl) {
  if (!rawUrl) {
    return '';
  }
  if (!rawUrl.startsWith('/downloads/')) {
    return encodeURI(rawUrl);
  }
  const rawPath = rawUrl.slice('/downloads/'.length);
  const encodedPath = rawPath
    .split('/')
    .map((segment) => encodeURIComponent(decodeURIComponent(segment)))
    .join('/');
  return `/downloads/${encodedPath}`;
}

function renderDownloadResult(data) {
  const sizeText = formatFileSize(data.size);
  const noteHtml = data.note ? `<p class="download-result-note muted">${data.note}</p>` : '';
  const encodedDownloadUrl = normalizeDownloadUrl(data.download_url);
  const linkHtml = encodedDownloadUrl
    ? `<a class="download-link-btn" href="${encodedDownloadUrl}" target="_blank" rel="noopener">下载文件</a>`
    : '';

  downloadResultEl.className = 'result download-result';
  downloadResultEl.innerHTML = `
    <div class="download-result-header">
      <strong>下载已完成</strong>
      <span class="download-result-size">${sizeText}</span>
    </div>
    <ul class="meta-list">
      <li>文件名：${data.filename || '未命名文件'}</li>
      <li>文件大小：${sizeText}</li>
    </ul>
    <div class="actions actions-inline download-result-actions">${linkHtml}</div>
    ${noteHtml}
  `;
}

function getImageSelectionInputs() {
  return Array.from(downloadForm.querySelectorAll(IMAGE_RESOURCE_SELECTOR));
}

function resetImageSelection() {
  imageSelectionField.hidden = true;
  imageSelectionList.innerHTML = '';
}

function renderImageSelection(resources) {
  if (!Array.isArray(resources) || resources.length <= 1) {
    resetImageSelection();
    return;
  }

  imageSelectionField.hidden = false;
  imageSelectionList.innerHTML = resources.map((item, index) => {
    const size = item.width && item.height ? ` · ${item.width}×${item.height}` : '';
    return `
      <label class="image-selection-item">
        <input type="checkbox" name="selected_resource_ids" value="${item.id}" checked />
        <span>第 ${index + 1} 张${size}</span>
      </label>
    `;
  }).join('');
}

function setToggleState(container, input, { visible = true, enabled = true }) {
  container.hidden = !visible;
  input.disabled = !visible || !enabled;
  if (!visible || !enabled) {
    input.checked = false;
  }
  container.classList.toggle('option-disabled', visible && !enabled);
}

function setOptionMeta(element, text = '', { hidden = false, cls = 'muted' } = {}) {
  if (!element) {
    return;
  }
  element.hidden = hidden || !text;
  element.className = `option-meta ${cls}`;
  element.textContent = text || '';
}

function setParseActionState(isBusy) {
  const hasSource = Boolean(sourceEl.value.trim());
  parseBtn.disabled = isBusy || !hasSource;
  parseRetryBtn.disabled = isBusy || !hasSource;
}

function setDownloadActionState(isBusy) {
  downloadBtn.disabled = isBusy || !lastParsed;
  downloadRetryBtn.disabled = isBusy || !lastDownloadPayload;
}

function syncParseRetryVisibility() {
  parseRetryBtn.hidden = !parseAttempted;
}

function syncDownloadRetryVisibility(visible = downloadAttempted) {
  downloadRetryBtn.hidden = !visible;
}

function resetDownloadForm() {
  downloadForm.reset();
  downloadForm.elements.platform.value = '';
  downloadForm.elements.content_type.value = '';
  downloadForm.elements.source_url.value = '';
  downloadForm.elements.target_quality.innerHTML = '<option value="auto">自动</option>';
  downloadForm.elements.output_mode.innerHTML = [
    '<option value="single">single</option>',
    '<option value="zip">zip</option>',
  ].join('');
  downloadForm.elements.naming_rule.value = 'title_platform_time';
  downloadForm.elements.text_format.value = 'txt';
  textFormatField.hidden = true;
  downloadForm.elements.text_format.disabled = true;
  resetImageSelection();
  qualityLabel.textContent = '清晰度';
  qualityField.hidden = false;
  setToggleState(removeWatermarkOption, downloadForm.elements.remove_watermark, { visible: true, enabled: false });
  setOptionMeta(removeWatermarkMeta, '解析后会显示当前平台的去水印支持状态。');
  setToggleState(includeCoverOption, downloadForm.elements.include_cover, { visible: true, enabled: false });
  setToggleState(includeTextOption, downloadForm.elements.include_text, { visible: true, enabled: false });
  lastDownloadPayload = null;
  downloadAttempted = false;
  setDownloadActionState(false);
  syncDownloadRetryVisibility(false);
  setParameterHint(DEFAULT_PARAMETER_HINT, 'muted');
  clearDownloadResult();
}

function renderParseResult(data) {
  const resources = (data.resources || []).map((item) => {
    const quality = item.quality_label ? ` · ${item.quality_label}` : ` · ${item.id}`;
    const hasEmbeddedResolution = typeof item.quality_label === 'string' && item.quality_label.includes('×');
    const size = item.width && item.height && !hasEmbeddedResolution ? ` (${item.width}×${item.height})` : '';
    const watermark = item.type === 'video' && item.watermark === true ? ' · 带水印源' : '';
    return `<li><strong>${item.type}</strong>${quality}${watermark}${size}</li>`;
  }).join('');

  parseResultEl.className = 'result';
  parseResultEl.innerHTML = `
    <h3>${data.title || '未命名内容'}</h3>
    <ul class="meta-list">
      <li>平台：${data.platform}</li>
      <li>类型：${data.content_type}</li>
      <li>作者：${data.author || '未知'}</li>
      <li>描述：${data.description || '—'}</li>
    </ul>
    <h4>资源列表</h4>
    <ul class="resource-list">${resources || '<li>暂无资源</li>'}</ul>
  `;
}

function fillDownloadForm(data) {
  const options = data.options || {};
  const isVideo = data.content_type === 'video';
  const isImagePost = data.content_type === 'image_post';
  const qualities = Array.isArray(options.qualities) ? options.qualities.filter(Boolean) : [];
  const outputModes = Array.isArray(options.supports_output_modes) && options.supports_output_modes.length
    ? options.supports_output_modes.filter(Boolean)
    : ['single', 'zip'];
  const supportedTextFormats = Array.isArray(options.supported_text_formats) && options.supported_text_formats.length
    ? options.supported_text_formats.filter(Boolean)
    : ['txt', 'md'];
  const supportsIncludeCover = Boolean(options.supports_include_cover);
  const supportsIncludeText = Boolean(options.supports_include_text);
  const canRemoveWatermark = Boolean(options.can_remove_watermark);
  const watermarkStatusText = typeof options.watermark_status_text === 'string'
    ? options.watermark_status_text.trim()
    : '';
  const imageResources = Array.isArray(data.resources)
    ? data.resources.filter((item) => item.type === 'image')
    : [];

  downloadForm.elements.platform.value = data.platform || '';
  downloadForm.elements.content_type.value = data.content_type || '';
  downloadForm.elements.source_url.value = sourceEl.value.trim();

  qualityLabel.textContent = isImagePost ? '图片质量' : '清晰度';
  qualityField.hidden = (!isVideo && !isImagePost) || (isImagePost && qualities.length === 0);

  const qualitySelect = downloadForm.elements.target_quality;
  qualitySelect.innerHTML = '<option value="auto">自动</option>';
  qualities.forEach((q) => {
    const option = document.createElement('option');
    option.value = q;
    option.textContent = q;
    qualitySelect.appendChild(option);
  });

  const outputModeSelect = downloadForm.elements.output_mode;
  outputModeSelect.innerHTML = outputModes
    .map((mode) => `<option value="${mode}">${mode}</option>`)
    .join('');
  outputModeSelect.value = isImagePost && outputModes.includes('zip') ? 'zip' : outputModes[0];

  setToggleState(removeWatermarkOption, downloadForm.elements.remove_watermark, {
    visible: isVideo,
    enabled: canRemoveWatermark,
  });
  setOptionMeta(
    removeWatermarkMeta,
    isVideo
      ? (watermarkStatusText || (canRemoveWatermark ? '当前视频支持去水印下载。' : '当前视频暂不支持去水印。'))
      : '',
    { hidden: !isVideo }
  );
  setToggleState(includeCoverOption, downloadForm.elements.include_cover, {
    visible: true,
    enabled: supportsIncludeCover,
  });
  setToggleState(includeTextOption, downloadForm.elements.include_text, {
    visible: true,
    enabled: supportsIncludeText,
  });

  const textFormatSelect = downloadForm.elements.text_format;
  textFormatField.hidden = !supportsIncludeText;
  textFormatSelect.disabled = !supportsIncludeText;
  textFormatSelect.innerHTML = supportedTextFormats
    .map((format) => `<option value="${format}">${format === 'md' ? 'Markdown' : format.toUpperCase()}</option>`)
    .join('');
  textFormatSelect.value = supportedTextFormats.includes('txt') ? 'txt' : supportedTextFormats[0];

  renderImageSelection(imageResources);

  const hintParts = [];
  hintParts.push(isImagePost ? '当前内容按图文参数展示。' : '当前内容按视频参数展示。');
  hintParts.push('可按需切换文件命名规则。');
  hintParts.push(`可用输出模式：${outputModes.join(' / ')}`);
  if (qualities.length) {
    hintParts.push(`可选${isImagePost ? '图片质量' : '清晰度'}：${qualities.join(' / ')}`);
  } else if (isImagePost) {
    hintParts.push('当前图文未解析出多档图片质量，下载会自动使用当前最佳公开图源。');
  }
  if (isVideo) {
    hintParts.push(watermarkStatusText || (canRemoveWatermark ? '当前视频支持去水印主文件下载。' : '去水印当前不可用。'));
  }
  if (!supportsIncludeCover) {
    hintParts.push('当前资源没有可附带的封面。');
  }
  if (supportsIncludeText) {
    hintParts.push(`文案可导出为：${supportedTextFormats.map((format) => format === 'md' ? 'Markdown' : format.toUpperCase()).join(' / ')}`);
  } else {
    hintParts.push('当前资源没有可导出的文案。');
  }
  if (isImagePost && imageResources.length > 1) {
    hintParts.push(`当前共 ${imageResources.length} 张图片，可自定义勾选需要下载的图片。`);
  }
  setParameterHint(hintParts.join(' '), 'muted');

  setDownloadActionState(false);
}

function buildDownloadPayload() {
  return {
    source_url: downloadForm.elements.source_url.value,
    platform: downloadForm.elements.platform.value,
    content_type: downloadForm.elements.content_type.value,
    remove_watermark: downloadForm.elements.remove_watermark.checked,
    target_quality: downloadForm.elements.target_quality.value,
    include_cover: downloadForm.elements.include_cover.checked,
    include_text: downloadForm.elements.include_text.checked,
    text_format: downloadForm.elements.text_format.value,
    output_mode: downloadForm.elements.output_mode.value,
    naming_rule: downloadForm.elements.naming_rule.value,
    selected_resource_ids: getImageSelectionInputs()
      .filter((input) => input.checked)
      .map((input) => input.value),
  };
}

async function runParse() {
  const source = sourceEl.value.trim();
  parseAttempted = true;
  syncParseRetryVisibility();

  if (!source) {
    setParseStatus('请先输入分享链接。', 'error');
    setParseActionState(false);
    return;
  }

  setParseActionState(true);
  setParseStatus('正在识别平台并解析链接...', 'muted');
  parseResultEl.className = 'result empty';
  parseResultEl.textContent = '解析中...';
  lastParsed = null;
  resetDownloadForm();
  clearDownloadResult('等待下载结果', 'empty');
  setDownloadStatus('请先完成解析，再开始下载。', 'muted');

  try {
    const response = await fetch('/api/parse', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ source }),
    });
    setParseStatus('正在整理解析结果...', 'muted');
    const json = await response.json();

    if (!response.ok || !json.success) {
      const message = json?.error?.message || '解析失败';
      setParseStatus(`${message} 可修改链接后重试。`, 'error');
      parseResultEl.className = 'result error';
      parseResultEl.textContent = message;
      setParameterHint('解析失败，参数面板未启用。', 'error');
      clearDownloadResult('解析失败，暂无下载结果。', 'empty');
      return;
    }

    lastParsed = json.data;
    renderParseResult(json.data);
    fillDownloadForm(json.data);
    setParseStatus('解析完成，可继续配置下载参数。', 'ok');
    setDownloadStatus(json.data.options?.note || '可继续配置参数并准备下载。', 'muted');
  } catch (error) {
    setParseStatus('解析请求失败，请检查网络后重试。', 'error');
    parseResultEl.className = 'result error';
    parseResultEl.textContent = '解析请求失败，请稍后重试。';
    setParameterHint('解析失败，参数面板未启用。', 'error');
    clearDownloadResult('解析失败，暂无下载结果。', 'empty');
  } finally {
    setParseActionState(false);
    setDownloadActionState(false);
  }
}

async function runDownload(payload) {
  if (!lastParsed) {
    setDownloadStatus('请先解析链接。', 'error');
    return;
  }

  const imageSelectionInputs = getImageSelectionInputs();
  if (imageSelectionInputs.length && !payload.selected_resource_ids.length) {
    setDownloadStatus('请至少勾选一张要下载的图片。', 'error');
    clearDownloadResult('请先选择至少一张图片，再开始下载。', 'error');
    return;
  }

  lastDownloadPayload = payload;
  downloadAttempted = true;
  syncDownloadRetryVisibility(true);
  setDownloadActionState(true);
  setDownloadStatus('正在校验参数并准备下载...', 'muted');
  clearDownloadResult('正在生成下载结果...', 'empty');

  try {
    const response = await fetch('/api/download', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    setDownloadStatus('正在整理下载结果...', 'muted');
    const json = await response.json();

    if (!response.ok || !json.success) {
      setDownloadStatus(`${json?.error?.message || '下载失败'} 可直接重试当前参数。`, 'error');
      clearDownloadResult('下载失败，请直接重试当前参数。', 'error');
      setDownloadActionState(false);
      return;
    }

    setDownloadStatus(`已完成：${json.data.filename}`, 'ok');
    renderDownloadResult(json.data);
    syncDownloadRetryVisibility(false);
  } catch (error) {
    setDownloadStatus('下载请求失败，请检查网络后重试当前参数。', 'error');
    clearDownloadResult('下载请求失败，请稍后重试。', 'error');
  } finally {
    setDownloadActionState(false);
  }
}

parseBtn.addEventListener('click', runParse);
parseRetryBtn.addEventListener('click', runParse);

sourceEl.addEventListener('input', () => {
  setParseActionState(false);
});

downloadForm.addEventListener('submit', async (event) => {
  event.preventDefault();
  await runDownload(buildDownloadPayload());
});

downloadRetryBtn.addEventListener('click', async () => {
  const payload = lastDownloadPayload || buildDownloadPayload();
  await runDownload(payload);
});

toggleAllImagesBtn.addEventListener('click', () => {
  const inputs = getImageSelectionInputs();
  if (!inputs.length) {
    return;
  }
  const shouldSelectAll = inputs.some((input) => !input.checked);
  inputs.forEach((input) => {
    input.checked = shouldSelectAll;
  });
});

resetDownloadForm();
setParseActionState(false);
setDownloadActionState(false);
syncParseRetryVisibility();
syncDownloadRetryVisibility(false);
