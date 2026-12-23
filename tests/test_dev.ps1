# Exercise the persistent launcher's context check without contacting Docker.
$ErrorActionPreference = 'Stop'
$launcher = Join-Path $PSScriptRoot '../scripts/dev.ps1'
$savedEnvironment = @{
    DOCKER_HOST = $env:DOCKER_HOST
    OPS_AGENT_PG_PORT = $env:OPS_AGENT_PG_PORT
    OPS_AGENT_DB_PASSWORD = $env:OPS_AGENT_DB_PASSWORD
    OPS_AGENT_PG_ADMIN_PASSWORD = $env:OPS_AGENT_PG_ADMIN_PASSWORD
    PGHOSTADDR = $env:PGHOSTADDR
    PGSERVICE = $env:PGSERVICE
}
$LASTEXITCODE = 0

function Invoke-DockerFixture {
    if ($args[0] -eq 'context' -and $args[1] -eq 'show') { return 'fixture' }
    if ($args[0] -eq 'context' -and $args[1] -eq 'inspect' -and $args[2] -eq 'fixture') {
        return $FixtureEndpoint
    }
    if ($args[0] -eq '--context' -and $args[1] -eq 'fixture' -and $args[2] -eq 'info') {
        # Stop before status can check any persistent database files.
        throw 'Reached checked context'
    }
    throw 'Unexpected Docker command'
}

function Test-ContextCheck([string]$FixtureEndpoint, [string]$Expected) {
    try {
        & $launcher status
        throw 'Context check did not stop at the Docker fixture'
    } catch {
        if ($_.Exception.Message -ne $Expected) { throw }
    }
}

Set-Alias -Name docker -Value Invoke-DockerFixture -Scope Local
try {
    $env:OPS_AGENT_DB_PASSWORD = $null
    $env:OPS_AGENT_PG_ADMIN_PASSWORD = $null
    $env:OPS_AGENT_PG_PORT = $null
    $env:DOCKER_HOST = 'tcp://synthetic.invalid'
    Test-ContextCheck 'unix:///var/run/docker.sock' 'Unset DOCKER_HOST and select a local Docker context.'
    $env:DOCKER_HOST = $null
    foreach ($endpoint in 'ssh://synthetic.invalid', 'tcp://synthetic.invalid', 'npipe:////remote/pipe/engine', '') {
        Test-ContextCheck $endpoint 'Select a local Docker socket or named pipe.'
    }
    Test-ContextCheck 'unix:///var/run/docker.sock' 'Reached checked context'
    Test-ContextCheck 'npipe:////./pipe/docker_engine' 'Reached checked context'
    foreach ($name in 'OPS_AGENT_DB_PASSWORD', 'OPS_AGENT_PG_ADMIN_PASSWORD') {
        Set-Item -LiteralPath "Env:\$name" -Value 'synthetic'
        Test-ContextCheck 'unix:///var/run/docker.sock' 'Unset OPS_AGENT_DB_PASSWORD and OPS_AGENT_PG_ADMIN_PASSWORD before using the persistent demo.'
        Remove-Item -LiteralPath "Env:\$name"
    }
    # Load functions in a child scope without starting a service or opening the saved file.
    & {
        . $launcher help | Out-Null
        $fixture = @('OPS_AGENT_PG_PORT=55432', "OPS_AGENT_DB_PASSWORD=$('a' * 48)", "OPS_AGENT_PG_ADMIN_PASSWORD=$('b' * 48)")
        foreach ($bad in 'OPS_AGENT_PG_PORT=65536', 'OPS_AGENT_PG_PORT=15432?host=other', 'unknown=synthetic') {
            try {
                $null = ConvertFrom-LocalDatabaseSettings @($bad, $fixture[1], $fixture[2])
                throw 'Accepted invalid local settings'
            } catch {
                if ($_.Exception.Message -notmatch '^(OPS_AGENT_PG_PORT must|Unexpected or duplicate entry)') { throw }
            }
        }
        try {
            $null = ConvertFrom-LocalDatabaseSettings @($fixture[0], 'OPS_AGENT_DB_PASSWORD=synthetic', $fixture[2])
            throw 'Accepted an invalid local password'
        } catch {
            if ($_.Exception.Message -ne 'Invalid or missing generated credential in .env.postgres. Restore the original file.') { throw }
        }
        $env:OPS_AGENT_PG_PORT = '15432'
        $env:PGHOSTADDR = '192.0.2.1'
        $env:PGSERVICE = 'fixture'
        function Read-DbEnv { return ConvertFrom-LocalDatabaseSettings $fixture }
        try {
            Invoke-WithLocalDatabase 'ops_agent' {
                if ($env:DATABASE_URL -notlike '*@127.0.0.1:15432/ops_agent' -or
                    $env:TEST_DATABASE_URL -notlike '*@127.0.0.1:15432/ops_agent_test' -or
                    (Test-Path Env:PGHOSTADDR) -or (Test-Path Env:PGSERVICE)) {
                    throw 'Local database environment was not isolated'
                }
                throw 'Synthetic failure'
            }
        } catch {
            if ($_.Exception.Message -ne 'Synthetic failure') { throw }
        }
        if ($env:PGHOSTADDR -ne '192.0.2.1' -or $env:PGSERVICE -ne 'fixture') {
            throw 'Caller environment was not restored'
        }
    }
    Write-Output 'PASS persistent Docker context and database isolation checks'
} finally {
    foreach ($name in $savedEnvironment.Keys) { Set-Item -LiteralPath "Env:\$name" -Value $savedEnvironment[$name] }
}
