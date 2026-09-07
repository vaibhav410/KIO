@echo off
rem Stops every KIO dev server.
rem  1) uvicorn reloader parents (python, cmdline has "uvicorn"), next dev (node), KIO launcher windows
rem  2) uvicorn *workers*: on Windows they are multiprocessing spawn processes whose command line
rem     never mentions uvicorn - they outlive their parent and keep serving the port with stale code.
rem  3) anything still listening on 8000 / 3000.
rem Matches python/node/cmd images only, so the shell running this script is never killed.
powershell -NoProfile -Command "for ($round = 0; $round -lt 6; $round++) { $parents = @(Get-CimInstance Win32_Process | Where-Object { ($_.Name -like 'python*' -and $_.CommandLine -like '*uvicorn*') -or ($_.Name -like 'node*' -and $_.CommandLine -like '*next*') -or ($_.Name -eq 'cmd.exe' -and $_.CommandLine -like '*KIO *') }); $workers = @(Get-CimInstance Win32_Process | Where-Object { $_.Name -like 'python*' -and $_.CommandLine -like '*multiprocessing*' -and (($parents.ProcessId -contains $_.ParentProcessId) -or -not (Get-Process -Id $_.ParentProcessId -ErrorAction SilentlyContinue)) }); $ports = @(Get-NetTCPConnection -LocalPort 8000,3000 -State Listen -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique | Where-Object { Get-Process -Id $_ -ErrorAction SilentlyContinue }); $ids = @($parents.ProcessId) + @($workers.ProcessId) + $ports | Where-Object { $_ } | Sort-Object -Unique; if ($ids.Count -eq 0) { break }; Write-Host ('stopping ' + ($ids -join ', ')); foreach ($id in $ids) { Stop-Process -Id $id -Force -ErrorAction SilentlyContinue }; Start-Sleep 2 }; Write-Host ('listeners left on 8000/3000: ' + @(Get-NetTCPConnection -LocalPort 8000,3000 -State Listen -ErrorAction SilentlyContinue).Count)"
echo [KIO] done.
