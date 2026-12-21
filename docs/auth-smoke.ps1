# Run with the local Vite and Django servers started. Creates a disposable account.
$ErrorActionPreference = 'Stop'
$origin = 'http://127.0.0.1:5173'
$jar = [IO.Path]::GetTempFileName()

function Invoke-NexusAuth($route, $method, $body, $csrf, $access) {
    # Feed sensitive headers and JSON through stdin instead of process arguments.
    $config = @("header = `"Origin: $origin`"")
    if ($csrf) { $config += "header = `"X-CSRFToken: $csrf`"" }
    if ($access) { $config += "header = `"Authorization: Bearer $access`"" }
    if ($body) {
        $json = ($body | ConvertTo-Json -Compress).Replace('"', '\"')
        $config += "json = `"$json`""
    }
    $result = $config | curl.exe -q --silent --show-error --fail --config - --cookie $jar --cookie-jar $jar --request $method "$origin/api/v1/auth/$route/" --write-out '\n%{http_code}'
    if ($LASTEXITCODE) { throw "Request failed at $route" }
    $lines = @($result)
    Write-Host "$method $route $($lines[-1])"
    if ($lines[-1] -ne '204') { return ($lines[0] | ConvertFrom-Json) }
}

try {
    $name = "smoke_$([guid]::NewGuid().ToString('N'))"
    $credentials = @{ username = $name; password = "Q!z-$([guid]::NewGuid().ToString('N'))-W@p"  }
    $csrf = (Invoke-NexusAuth csrf GET).csrf_token
    $account = Invoke-NexusAuth register POST ($credentials + @{email = "$name@example.invalid"}) $csrf
    $login = Invoke-NexusAuth login POST $credentials $csrf
    # Login replaced both the CSRF cookie and its masked header value.
    $csrf = $login.csrf_token
    $me = Invoke-NexusAuth me GET $null $null $login.access
    if ($me.id -ne $account.id) { throw 'Unexpected identity' }
    $renewed = Invoke-NexusAuth refresh POST $null $csrf
    $me = Invoke-NexusAuth me GET $null $null $renewed.access
    Invoke-NexusAuth logout POST $null $csrf
} finally {
    Remove-Item -LiteralPath $jar
}
