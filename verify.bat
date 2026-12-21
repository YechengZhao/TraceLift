@echo off
setlocal
cd /d "%~dp0"
set "PY=.venv\Scripts\python.exe"
set "PYTHONPATH="
set "PYTHONHOME="
set "TL_EMBEDDING="
set "PYTHONUTF8=1"
if not exist "%PY%" (
 echo Run start.bat first.
 goto fail
)
if not exist data mkdir data
"%PY%" scripts\check_results.py || goto fail
"%PY%" -m pytest -q || goto fail
"%PY%" scripts\eval_search.py > data\search-repeat.json || goto fail
"%PY%" scripts\eval_pipeline.py > data\pipeline-repeat.json || goto fail
"%PY%" scripts\eval_recovery.py > data\recovery-repeat.json || goto fail
"%PY%" scripts\evaluate.py --mode local > data\local-repeat.json || goto fail
"%PY%" -c "import json,pathlib; read=lambda n:json.loads(pathlib.Path('data/'+n+'-repeat.json').read_text(encoding='utf8')); print(read('search')['summary']); print('History hits:',read('pipeline')['hit_counts']); print('Recovery:',read('recovery')['recoveries_passed']); print('Local:',read('local')['matched'])" || goto fail
echo Finished. See data\*-repeat.json. Live Qwen and load tests are separate.
pause
exit /b 0
:fail
echo Check the error lines above.
pause
exit /b 1
