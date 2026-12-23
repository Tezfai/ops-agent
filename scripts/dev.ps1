<#
.SYNOPSIS
  Local development commands for ops-agent (synthetic data, simulated refunds).

.DESCRIPTION
  doctor      Show configuration and local service status (no secrets, no inference).
  demo        Start a temporary API, mock worker and fresh database with the built console.
  demo-check  Rehearse the temporary demo in Edge, check its ledger and exit.
  setup       Create .venv if needed, install dependencies, start local PostgreSQL,
              wait for readiness, migrate and seed the demo database.
  start       Start PostgreSQL if stopped, check the schema, run the API on 127.0.0.1:8000
              in the foreground (Ctrl+C stops the API). Does not reseed.
  browser     Build and test the console against isolated schemas with Edge.
  verify      Run backend lint, the CI test selection and both local scenario modes.
  metrics     Read a summary from the local demo database.
  recovery    Test the package, restore, shared roles and worker alerts in isolated containers.
  test        Run the test suite against the separate local test database.
  stop        Stop PostgreSQL. Data is preserved in the ops-agent-pgdata volume.
  status      Show the container state.
  reset-demo  DESTRUCTIVE: delete the local ops-agent-pgdata volume after confirmation.

  Credentials for the local container are generated once into the ignored
  file named .env.postgres. The project .env is never read or modified by this script.
  DATABASE_URL and TEST_DATABASE_URL are set only for the commands this script
  launches, and restored afterwards, so the local database is used even when the
  project .env points elsewhere. If Windows reserves 55432, set OPS_AGENT_PG_PORT
  to an available port in each demo terminal. Verification uses dynamic ports.
  Select a local Docker context with DOCKER_HOST unset. Persistent commands
  use the checked context for the entire operation.

.EXAMPLE
  .\scripts\dev.ps1 setup
  .\scripts\dev.ps1 start
  .\scripts\dev.ps1 test -PytestArgs tests\test_integration.py
#>
[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [ValidateSet('help', 'doctor', 'setup', 'start', 'worker', 'migrate', 'demo', 'demo-check', 'browser', 'verify', 'metrics', 'recovery', 'test', 'stop', 'status', 'reset-demo')]
    [string]$Command = 'help',
    [string[]]$PytestArgs = @(),
    [int]$ApiPort = 8000
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 3.0

$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root '.venv\Scripts\python.exe'
$ComposeFile = Join-Path $Root 'compose.yaml'
$DbEnvFile = Join-Path $Root '.env.postgres'
$ComposeProject = 'ops-agent-local'
$Container = 'ops-agent-postgres'
$Volume = 'ops-agent-pgdata'
$DefaultPgPort = 55432

function Assert-LocalPort([string]$Port) {
    if ($Port -notmatch '^[1-9][0-9]{0,4}\z' -or [int]$Port -gt 65535) {
        throw 'OPS_AGENT_PG_PORT must be a valid local port number.'
    }
}

# Compose gives shell variables priority over --env-file. Keep credentials
# consistent with the file used by the app, including on the first volume init.
if ($Command -in @('doctor', 'setup', 'start', 'worker', 'migrate', 'metrics', 'test', 'stop', 'status', 'reset-demo')) {
    if ($env:OPS_AGENT_PG_PORT) { Assert-LocalPort $env:OPS_AGENT_PG_PORT }
    if ($env:OPS_AGENT_DB_PASSWORD -or $env:OPS_AGENT_PG_ADMIN_PASSWORD) {
        throw 'Unset OPS_AGENT_DB_PASSWORD and OPS_AGENT_PG_ADMIN_PASSWORD before using the persistent demo.'
    }
}

function Write-Step([string]$Message) { Write-Host "==> $Message" -ForegroundColor Cyan }

# Run a native probe whose failure is expected; Windows PowerShell 5.1 would otherwise turn its
# stderr into a terminating error under ErrorActionPreference=Stop. Returns stdout; check $LASTEXITCODE.
function Invoke-Probe {
    param([string]$FilePath, [string[]]$Arguments)
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try { return (& $FilePath @Arguments 2>$null) } finally { $ErrorActionPreference = $previous }
}

function Invoke-Native {
    param([string]$FilePath, [string[]]$Arguments, [string]$What)
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try { & $FilePath @Arguments 2>&1 | ForEach-Object { "$_" } | Out-Host } finally { $ErrorActionPreference = $previous }
    if ($LASTEXITCODE -ne 0) { throw "$What failed (exit code $LASTEXITCODE)." }
}

function Assert-Python {
    if (-not (Test-Path $Python)) { throw "Missing $Python. Run: .\scripts\dev.ps1 setup" }
}

function Assert-Docker {
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        throw 'Docker CLI not found. Install Docker Desktop, or provide your own local PostgreSQL and set DATABASE_URL.'
    }
    # Check CLI metadata before contacting an engine, even for stop and reset-demo.
    if ($env:DOCKER_HOST) { throw 'Unset DOCKER_HOST and select a local Docker context.' }
    $context = Invoke-Probe 'docker' @('context', 'show')
    if ($LASTEXITCODE -ne 0 -or $context -isnot [string] -or -not $context) {
        throw 'Cannot determine the current Docker context.'
    }
    $endpoint = Invoke-Probe 'docker' @('context', 'inspect', $context, '--format', '{{.Endpoints.docker.Host}}')
    if ($LASTEXITCODE -ne 0 -or $endpoint -isnot [string] -or
        $endpoint -cnotmatch '^(unix:///|npipe:////\./pipe/)') {
        throw 'Select a local Docker socket or named pipe.'
    }
    $script:LocalDockerContext = $context
    $null = Invoke-Probe 'docker' @('--context', $LocalDockerContext, 'info', '--format', '{{.ServerVersion}}')
    if ($LASTEXITCODE -ne 0) { throw 'Docker daemon is not running. Start Docker Desktop and retry.' }
}

function Test-VolumeExists {
    $null = Invoke-Probe 'docker' @('--context', $LocalDockerContext, 'volume', 'inspect', $Volume)
    return ($LASTEXITCODE -eq 0)
}

function New-RandomSecret {
    $bytes = New-Object byte[] 24
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
    return -join ($bytes | ForEach-Object { $_.ToString('x2') })
}

function Initialize-DbEnvFile {
    if (Test-Path $DbEnvFile) { return }
    if (Test-VolumeExists) {
        throw ".env.postgres is missing but volume '$Volume' already exists, so its passwords are unknown. " +
              "Restore .env.postgres, or run '.\scripts\dev.ps1 reset-demo' to delete the local demo data."
    }
    $null = Invoke-Probe 'git' @('-C', $Root, 'check-ignore', '-q', '--', '.env.postgres')
    if ($LASTEXITCODE -ne 0) { throw '.env.postgres is not ignored by Git; refusing to write credentials.' }
    Write-Step 'Generating local-only database credentials in .env.postgres (ignored by Git)'
    $content = @(
        '# Generated by scripts/dev.ps1 for the loopback-only local PostgreSQL container.',
        "OPS_AGENT_PG_PORT=$DefaultPgPort",
        "OPS_AGENT_PG_ADMIN_PASSWORD=$(New-RandomSecret)",
        "OPS_AGENT_DB_PASSWORD=$(New-RandomSecret)"
    )
    [System.IO.File]::WriteAllLines($DbEnvFile, $content, (New-Object System.Text.UTF8Encoding($false)))
}

function ConvertFrom-LocalDatabaseSettings([string[]]$Lines) {
    $values = @{}
    foreach ($line in $Lines) {
        if ($line -match '^\s*(#|$)') { continue }
        if ($line -cnotmatch '^(OPS_AGENT_PG_PORT|OPS_AGENT_PG_ADMIN_PASSWORD|OPS_AGENT_DB_PASSWORD)=(.*)$' -or
            $values.ContainsKey($Matches[1])) {
            throw 'Unexpected or duplicate entry in .env.postgres. Restore the generated file.'
        }
        $values[$Matches[1]] = $Matches[2]
    }
    foreach ($key in 'OPS_AGENT_DB_PASSWORD', 'OPS_AGENT_PG_ADMIN_PASSWORD') {
        if ($values[$key] -cnotmatch '^[0-9a-f]{48}\z') {
            throw 'Invalid or missing generated credential in .env.postgres. Restore the original file.'
        }
    }
    Assert-LocalPort $values['OPS_AGENT_PG_PORT']
    if ($env:OPS_AGENT_PG_PORT) { $values['OPS_AGENT_PG_PORT'] = $env:OPS_AGENT_PG_PORT }
    return $values
}

function Read-DbEnv {
    if (-not (Test-Path $DbEnvFile)) { throw 'Missing .env.postgres. Run: .\scripts\dev.ps1 setup' }
    return ConvertFrom-LocalDatabaseSettings ([System.IO.File]::ReadAllLines($DbEnvFile))
}

function Get-LocalUrl([hashtable]$DbEnv, [string]$Database) {
    return "postgresql://ops_agent:$($DbEnv['OPS_AGENT_DB_PASSWORD'])@127.0.0.1:$($DbEnv['OPS_AGENT_PG_PORT'])/$Database"
}

function Invoke-Compose([string[]]$Arguments) {
    $null = Read-DbEnv
    Invoke-Native 'docker' (@('--context', $LocalDockerContext, 'compose', '--project-name', $ComposeProject, '--file', $ComposeFile,
                              '--env-file', $DbEnvFile) + $Arguments) "docker compose $($Arguments[0])"
}

function Wait-Database([int]$TimeoutSeconds = 90) {
    Write-Step 'Waiting for PostgreSQL to become healthy'
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        $health = Invoke-Probe 'docker' @('--context', $LocalDockerContext, 'inspect', '--format', '{{.State.Health.Status}}', $Container)
        if ($LASTEXITCODE -eq 0 -and $health -eq 'healthy') { return }
        Start-Sleep -Seconds 2
    }
    throw "PostgreSQL did not become healthy within $TimeoutSeconds s. Inspect: docker logs $Container"
}

function Start-Database {
    Assert-Docker
    Initialize-DbEnvFile
    Write-Step 'Starting local PostgreSQL (127.0.0.1 only)'
    Invoke-Compose @('up', '--detach', '--wait', '--wait-timeout', '90', 'postgres')
    Wait-Database
}

# Run a block with DATABASE_URL / TEST_DATABASE_URL pointing at the local container, then restore.
function Invoke-WithLocalDatabase([string]$Database, [scriptblock]$Block, [hashtable]$Extra = @{}) {
    $dbEnv = Read-DbEnv
    # libpq can use an inherited host address even for a loopback URL.
    $libpq = @([Environment]::GetEnvironmentVariables('Process').Keys | Where-Object { $_ -like 'PG*' })
    $names = @('DATABASE_URL', 'TEST_DATABASE_URL') + @($Extra.Keys) + $libpq
    $saved = @{}
    foreach ($name in $names) { $saved[$name] = [Environment]::GetEnvironmentVariable($name, 'Process') }
    try {
        foreach ($name in $libpq) { Remove-Item -LiteralPath "Env:\$name" }
        [Environment]::SetEnvironmentVariable('DATABASE_URL', (Get-LocalUrl $dbEnv $Database), 'Process')
        [Environment]::SetEnvironmentVariable('TEST_DATABASE_URL', (Get-LocalUrl $dbEnv 'ops_agent_test'), 'Process')
        foreach ($name in $Extra.Keys) { [Environment]::SetEnvironmentVariable($name, $Extra[$name], 'Process') }
        & $Block
    } finally {
        foreach ($name in $names) {
            if ($null -eq $saved[$name]) { Remove-Item -LiteralPath "Env:\$name" -ErrorAction SilentlyContinue }
            else { [Environment]::SetEnvironmentVariable($name, $saved[$name], 'Process') }
        }
    }
}

function Invoke-Setup {
    if (-not (Test-Path $Python)) {
        Write-Step 'Creating .venv (Python 3.10 or later required)'
        if (Get-Command py -ErrorAction SilentlyContinue) {
            Invoke-Native 'py' @('-3', '-m', 'venv', (Join-Path $Root '.venv')) 'Creating .venv'
        } else {
            Invoke-Native 'python' @('-m', 'venv', (Join-Path $Root '.venv')) 'Creating .venv'
        }
    }
    Write-Step 'Installing application and test dependencies into .venv'
    Invoke-Native $Python @('-m', 'pip', 'install', '--disable-pip-version-check', '--quiet', '-e', "$Root[test]") 'pip install'
    Start-Database
    Invoke-WithLocalDatabase 'ops_agent' {
        Write-Step 'Applying migrations to the local demo database'
        Invoke-Native $Python @((Join-Path $Root 'scripts\migrate.py')) 'Migration'
        Write-Step 'Seeding synthetic demo data (repeatable; keeps existing proposals and refunds)'
        Invoke-Native $Python @((Join-Path $Root 'scripts\seed.py')) 'Seed'
    }
    Write-Host ''
    Write-Host 'Setup complete. Start the API with: .\scripts\dev.ps1 start' -ForegroundColor Green
    Write-Host "Then open http://127.0.0.1:$ApiPort/docs"
}

function Invoke-Start {
    Assert-Python
    Start-Database
    Invoke-WithLocalDatabase 'ops_agent' {
        Write-Step 'Checking configuration and schema (doctor)'
        Invoke-Native $Python @('-m', 'ops_agent.doctor') 'Doctor (fix the blockers above, or run setup)'
        Write-Host ''
        Write-Host "API: http://127.0.0.1:$ApiPort/docs   health: http://127.0.0.1:$ApiPort/health/ready" -ForegroundColor Green
        Write-Host 'Press Ctrl+C to stop the API. PostgreSQL keeps running; use .\scripts\dev.ps1 stop.'
        Invoke-Native $Python @('-m', 'uvicorn', 'ops_agent.main:app', '--host', '127.0.0.1', '--port', "$ApiPort",
                               '--no-proxy-headers', '--no-access-log') 'API server'
    }
}

function Invoke-Test {
    Assert-Python
    Start-Database
    # Both URLs point at the disposable test database so nothing in a test run can reach the demo
    # or a remote database. Tests create and drop only their own randomly named schemas.
    Invoke-WithLocalDatabase 'ops_agent_test' {
        Write-Step 'Running tests against the local ops_agent_test database'
        Invoke-Native $Python (@('-m', 'pytest', '-q', '-rs') + $PytestArgs) 'Tests'
    } @{ OPS_AGENT_TEST_USE_DEV_DATABASE = '1' }
}

function Invoke-Doctor {
    Assert-Python
    if ((Test-Path $DbEnvFile) -and (Get-Command docker -ErrorAction SilentlyContinue)) {
        Invoke-WithLocalDatabase 'ops_agent' { & $Python -m ops_agent.doctor }
    } else {
        & $Python -m ops_agent.doctor
    }
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

function Invoke-Stop {
    Assert-Docker
    if (-not (Test-Path $DbEnvFile)) { Write-Host 'Nothing to stop: local database was never set up.'; return }
    Write-Step 'Stopping local PostgreSQL (data preserved)'
    Invoke-Compose @('stop', 'postgres')
}

function Invoke-Status {
    Assert-Docker
    if (-not (Test-Path $DbEnvFile)) { Write-Host 'Local database not set up. Run: .\scripts\dev.ps1 setup'; return }
    Invoke-Compose @('ps', '--all')
}

function Invoke-ResetDemo {
    Assert-Docker
    if (-not (Test-VolumeExists)) { Write-Host "Volume '$Volume' does not exist; nothing to reset."; return }
    Write-Host "This permanently deletes ALL local demo and test data in Docker volume '$Volume'." -ForegroundColor Yellow
    Write-Host 'It does not touch .env, any remote database, or other Docker volumes.'
    $answer = Read-Host "Type the volume name ($Volume) to confirm"
    if ($answer -ne $Volume) { Write-Host 'Cancelled.'; return }
    Invoke-Compose @('down', '--volumes', 'postgres')
    Write-Host 'Local demo data deleted. Run .\scripts\dev.ps1 setup to recreate it.'
}

Push-Location -LiteralPath $Root
try {
    switch ($Command) {
        'help'       { Get-Help $PSCommandPath -Detailed }
        'doctor'     { Invoke-Doctor }
        'setup'      { Invoke-Setup }
        'demo' {
            Assert-Python
            & $Python -B -m scripts.demo --port $ApiPort
            if ($LASTEXITCODE) { throw "Temporary demo failed (exit code $LASTEXITCODE)." }
        }
        'demo-check' {
            Assert-Python
            Invoke-Native $Python @('-B', '-m', 'scripts.demo', '--check') 'Demo rehearsal'
        }
        'start'      { Invoke-Start }
        'worker' {
            Assert-Python
            Start-Database
            Invoke-WithLocalDatabase 'ops_agent' {
                Invoke-Native $Python @('-m', 'ops_agent.doctor') 'Doctor'
                Write-Step 'Running the investigation worker locally. Press Ctrl+C to stop.'
                Invoke-Native $Python @('-m', 'ops_agent.worker') 'Worker'
            }
        }
        'migrate' {
            Assert-Python
            Start-Database
            Invoke-WithLocalDatabase 'ops_agent' {
                Invoke-Native $Python @((Join-Path $Root 'scripts\migrate.py')) 'Migration'
            }
        }
        'browser' {
            Assert-Python
            Invoke-Native 'npm.cmd' @('--prefix', 'web', 'run', 'build') 'Console build'
            Invoke-Native $Python @('-B', '-m', 'scripts.local_checks', 'browser') 'Browser verification'
        }
        'verify' {
            Assert-Python
            & (Join-Path $Root 'tests/test_dev.ps1')
            Invoke-Native $Python @('-B', '-m', 'scripts.local_checks', 'verify') 'Backend verification'
        }
        'metrics' {
            Assert-Python
            Invoke-WithLocalDatabase 'ops_agent' {
                Invoke-Native $Python @('-B', '-m', 'scripts.operations') 'Metrics'
            } @{ PYTHON_DOTENV_DISABLED = '1' }
        }
        'recovery' {
            Assert-Python
            Invoke-Native $Python @('-B', '-m', 'scripts.recovery', '--build') 'Recovery drill'
        }
        'test'       { Invoke-Test }
        'stop'       { Invoke-Stop }
        'status'     { Invoke-Status }
        'reset-demo' { Invoke-ResetDemo }
    }
} finally {
    Pop-Location
}
