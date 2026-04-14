from app.utils.naming import MAX_FILENAME_BYTES, build_output_basename, ensure_unique_path, sanitize_filename


def test_sanitize_filename_cleans_illegal_chars_and_truncates():
    raw = '  title / with : invalid * chars? and spaces  '
    cleaned = sanitize_filename(raw)

    assert cleaned.startswith('title_')
    assert all(char not in cleaned for char in '/:*?"<>|')
    assert ' ' not in cleaned
    assert len(sanitize_filename('x' * 200).encode('utf-8')) == MAX_FILENAME_BYTES
    assert sanitize_filename('   ', fallback='fallback-name') == 'fallback-name'


def test_sanitize_filename_truncates_by_utf8_bytes_for_cjk_titles():
    cleaned = sanitize_filename('测' * 200)

    assert len(cleaned.encode('utf-8')) <= MAX_FILENAME_BYTES
    assert cleaned


def test_build_output_basename_supports_default_rule():
    basename = build_output_basename('bilibili', '测试 标题', naming_rule='default')

    assert basename.startswith('bilibili_')


def test_build_output_basename_supports_title_rule():
    basename = build_output_basename('bilibili', '测试 标题', naming_rule='title')

    assert basename == '测试_标题'


def test_build_output_basename_supports_title_platform_time_rule():
    basename = build_output_basename('bilibili', '测试 标题', naming_rule='title_platform_time')

    assert basename.startswith('测试_标题_bilibili_')


def test_ensure_unique_path_adds_numeric_suffix_for_files_and_dirs(tmp_path):
    file_path = tmp_path / 'sample.zip'
    file_path.write_text('first', encoding='utf-8')
    second_file = ensure_unique_path(file_path)
    second_file.write_text('second', encoding='utf-8')
    third_file = ensure_unique_path(file_path)

    directory_path = tmp_path / 'bundle'
    directory_path.mkdir()
    second_directory = ensure_unique_path(directory_path)

    assert second_file.name == 'sample_1.zip'
    assert third_file.name == 'sample_2.zip'
    assert second_directory.name == 'bundle_1'
