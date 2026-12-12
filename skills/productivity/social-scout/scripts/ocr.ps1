param(
    [switch] $Probe,
    [string] $ImagePath,
    [string] $Language
)

# Windows PowerShell 5.1 + 本机已安装的 OCR 语言包。标准输出为 UTF-8 JSON。
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

function Wait-ScoutWinRT($Operation, [Type] $ResultType) {
    $task = $script:asTask.MakeGenericMethod($ResultType).Invoke($null, @($Operation))
    $task.GetAwaiter().GetResult()
}

try {
    Add-Type -AssemblyName System.Runtime.WindowsRuntime
    $engineType = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
    $languages = @($engineType::AvailableRecognizerLanguages | ForEach-Object { $_.LanguageTag })
    if ($Probe) {
        @{ available = ($languages.Count -gt 0); languages = $languages; max_dimension = $engineType::MaxImageDimension } |
            ConvertTo-Json -Compress
        exit 0
    }

    if (!$ImagePath -or $ImagePath -match '^[\\/]{2}|:(?![\\/])|^[a-z]{2,}:') {
        throw '只接受本地图片文件。'
    }
    $path = [IO.Path]::GetFullPath($ImagePath)
    $root = [IO.Path]::GetPathRoot($path)
    if ($root -notmatch '^[a-z]:\\$' -or [IO.DriveInfo]::new($root).DriveType -notin 'Fixed','Removable','Ram') {
        throw '只接受本地磁盘文件。'
    }
    $current = $root
    foreach ($part in $path.Substring($root.Length).Split('\')) {
        $current = [IO.Path]::Combine($current, $part)
        if ([IO.File]::GetAttributes($current) -band [IO.FileAttributes]::ReparsePoint) {
            throw '请使用本地文件的实际路径。'
        }
    }
    if (![IO.File]::Exists($path) -or [IO.Path]::GetExtension($path) -notin '.png','.jpg','.jpeg','.bmp') {
        throw '请提供本地 PNG、JPEG 或 BMP 图片。'
    }
    if (!$Language) {
        $Language = if ($languages -contains 'zh-Hans-CN') { 'zh-Hans-CN' } else { $languages[0] }
    }
    if (!$Language -or $languages -notcontains $Language) {
        throw "缺少指定 OCR 语言包。本机可用语言 $languages"
    }
    $lang = [Windows.Globalization.Language, Windows.Globalization, ContentType=WindowsRuntime]::new($Language)
    $engine = $engineType::TryCreateFromLanguage($lang)
    if (!$engine) { throw 'Windows OCR 引擎不可用。' }

    $script:asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() |
        Where-Object {
            $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and
            $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation' + [char]96 + '1'
        } | Select-Object -First 1
    $fileType = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
    $streamType = [Windows.Storage.Streams.IRandomAccessStream, Windows.Storage.Streams, ContentType=WindowsRuntime]
    $decoderType = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
    $bitmapType = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
    $resultType = [Windows.Media.Ocr.OcrResult, Windows.Foundation, ContentType=WindowsRuntime]
    $file = Wait-ScoutWinRT ($fileType::GetFileFromPathAsync($path)) $fileType
    $stream = Wait-ScoutWinRT ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) $streamType
    try {
        $decoder = Wait-ScoutWinRT ($decoderType::CreateAsync($stream)) $decoderType
        if ([Math]::Max($decoder.PixelWidth, $decoder.PixelHeight) -gt $engineType::MaxImageDimension) {
            throw '图片尺寸超出 Windows OCR 限制，请分块处理并保留原图位置。'
        }
        $bitmap = Wait-ScoutWinRT ($decoder.GetSoftwareBitmapAsync(
            [Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8,
            [Windows.Graphics.Imaging.BitmapAlphaMode]::Premultiplied)) $bitmapType
        try {
            $result = Wait-ScoutWinRT ($engine.RecognizeAsync($bitmap)) $resultType
            $text = ($result.Lines | ForEach-Object { $_.Text }) -join [Environment]::NewLine
            if ([string]::IsNullOrWhiteSpace($text)) { throw '未识别到文字，请人工核对原图。' }
            @{ language = $Language; text = $text } | ConvertTo-Json -Compress
        } finally { $bitmap.Dispose() }
    } finally { $stream.Dispose() }
} catch {
    @{ error = $_.Exception.Message } | ConvertTo-Json -Compress
    exit 1
}
