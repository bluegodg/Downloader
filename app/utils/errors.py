class DownloaderError(Exception):
    status_code = 400
    code = 'downloader_error'

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class InvalidInputError(DownloaderError):
    status_code = 400
    code = 'invalid_input'


class InvalidUrlError(DownloaderError):
    status_code = 400
    code = 'invalid_url'


class UnsupportedPlatformError(DownloaderError):
    status_code = 400
    code = 'unsupported_platform'


class ParseFailedError(DownloaderError):
    status_code = 422
    code = 'parse_failed'


class PlatformFeatureNotImplementedError(DownloaderError):
    status_code = 501
    code = 'platform_feature_not_implemented'


class DownloadFailedError(DownloaderError):
    status_code = 500
    code = 'download_failed'
