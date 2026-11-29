# Research Engineering Control Center

Run `./CONTROL_CENTER.command` on macOS. It creates `.venv` if needed, installs project dependencies, then opens a menu to launch the app, run full QA, test PRI/IASR, run benchmark tests, inspect the latest report, and install/uninstall daily QA.

CLI alternatives from the project root:

```bash
python control_center/console.py launch
python control_center/console.py qa
python control_center/console.py pri
python control_center/console.py iasr
python control_center/console.py benchmark
python control_center/console.py status
python control_center/console.py report
```

Safety model: no automatic source edits, commits, merges, deployments, credential access, or unrestricted web crawling. Live provider runs remain opt-in and rate-limited. Keep the terminal open while the Streamlit app runs.
