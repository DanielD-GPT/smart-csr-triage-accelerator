param([switch]$Policy, [string]$OutDirectory)

$ErrorActionPreference = 'Stop'
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    if (!$OutDirectory) { $OutDirectory = Join-Path (Get-Location) 'reports/infra' }
    $out = (New-Item -ItemType Directory -Force -Path $OutDirectory).FullName
    $template = Join-Path $out 'main.json'
    az bicep build --file (Join-Path 'infra' 'main.bicep') --outfile $template
    if ($LASTEXITCODE) { exit $LASTEXITCODE }
    az bicep build --file (Join-Path 'infra' 'workflow-host.bicep') --outfile (Join-Path $out 'workflow-host.json')
    if ($LASTEXITCODE) { exit $LASTEXITCODE }
    az bicep build --file (Join-Path 'infra' 'azd.bicep') --outfile (Join-Path $out 'azd.json')
    if ($LASTEXITCODE) { exit $LASTEXITCODE }
    foreach ($profile in @('dev', 'prod')) {
        $params = Join-Path $out "$profile.parameters.json"
        az bicep build-params --file (Join-Path 'infra' "main.$profile.bicepparam") --outfile $params
        if ($LASTEXITCODE) { exit $LASTEXITCODE }
        if ($Policy) {
            Import-Module PSRule.Rules.Azure -ErrorAction Stop
            $inputDir = Join-Path $out "$profile-$([Guid]::NewGuid().ToString('N'))"
            Export-AzRuleTemplateData -TemplateFile $template -ParameterFile $params `
                -ResourceGroup @{ Name = "rg-csr-$profile"; Location = 'eastus2' } `
                -OutputPath $inputDir | Out-Null
            $data = Get-ChildItem -LiteralPath $inputDir -File -Filter '*.json'
            if (!$data) { throw "PSRule produced no expanded resources for $profile." }
            Invoke-PSRule -InputPath @($data.FullName) -Module PSRule.Rules.Azure -Outcome Fail,Error `
                -OutputFormat Json -OutputPath (Join-Path $out "$profile.psrule.json")
            $report = Join-Path $out "$profile.psrule.json"
            $count = if (Test-Path -LiteralPath $report) {
                @(Get-Content -Raw -LiteralPath $report | ConvertFrom-Json).Count
            } else { 0 }
            Write-Output "$profile PSRule finding count: $count"
        }
    }
} finally {
    Pop-Location
}
