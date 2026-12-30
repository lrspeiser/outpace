# Outpace for Windows

This x64 desktop preview uses the existing Python CAD, chat, project, simulator and MCP modules, the Rust model compiler and the shared offline study renderer. A Windows Forms host owns the file pickers and the JSON line connection to the embedded runtime. The local WebView2 workspace uses Three.js. The installer contains the runtime, Windows wheels, design examples, solver modules and UI.

## Install and run

Run Outpace-Setup-x64.exe as a regular Windows 11 user with Edge WebView2 installed. Allow at least 2 GB for setup and additional space for projects. The preview is unsigned. Start Outpace from the Start menu. A project can be opened through the Projects picker or by passing its absolute path to Outpace.exe. Startup requires a working Windows AI client. The ChatGPT path checks the local Codex login and an authenticated usage request on every launch. Claude Code and Antigravity require an explicit short test message. If verification fails, retry or sign in from the connection screen. The offline plate exercise is available inside a verified session.

The Stop button beside chat and Escape stop the current operation. The engine saves completed previews while the model works. Cancellation restarts the engine and rechecks the connection. Inspect the saved results before sending another message. Disconnect in AI connection forgets Outpace’s preference. It leaves the Windows provider signed in.

* Programs live under <code>%LOCALAPPDATA%\Programs\Outpace\App-0.19.116-preview.6</code>. Each version uses a separate application directory. Start a new window from the Start menu after installation. Close older windows after saving drafts. Close the same version before reinstalling it.
* Project data lives under <code>%LOCALAPPDATA%\Outpace\Workspace</code>. Use Save a copy for the current applied native revision and Files for the displayed artifacts. Native files contain design history. Back up the workspace separately for chats and attachments.
* The bundled Outpace-MCP.cmd launches the desktop MCP server on stdio with the same workspace. Give this access only to a trusted local client. The Tools tab is an advanced direct interface to the server. Read each tool's description and check the arguments before execution.
* Uninstall through Windows Settings. User workspaces and test results remain outside the program directory.

## Build from the repository root

Use macOS with Python 3.11 or 3.12 and the repository dependencies, uv, Rust, CMake, Ninja, LLVM-MinGW and NSIS. The tested cross compiler was LLVM-MinGW 20261215 UCRT, with CMake 3.31.6 and NSIS 3.13. Set LLVM_MINGW to its unpacked directory. Use a dedicated build directory outside the checkout.

~~~sh
export BUILD="$HOME/outputs/outpace-win-build"
rustup target add x86_64-pc-windows-gnu
bash desktop/windows/cross-model.sh
bash desktop/windows/cross-motion.sh "$BUILD"
python desktop/windows/package.py "$BUILD" --runtime
~~~

In a Windows build directory, extract runtime.tar.gz and source.tar.gz. Run build.cmd with the Windows .NET Framework 4 compiler. Return Outpace.exe to the build directory on the Mac and finish packaging.

~~~sh
python desktop/windows/package.py "$BUILD" --exe "$BUILD/Outpace.exe"
~~~

The Python, GitHub CLI and WebView2 downloads, Three.js, portable MuJoCo source and reviewed simulator wheels are pinned by digest. The main Python dependencies use the uv lock file. The build requires network access for missing dependencies. The optional baseline MuJoCo runtime uses the upstream C solver compiled without AVX. Only its calls used by Outpace are exposed by the local adapter. On processors advertising AVX the embedded interpreter uses the regular upstream Python package.

## Verify the installed app

These commands use temporary workspaces. Run each individually in Windows PowerShell. Check the exit code and the final PASS lines. The window test writes a JSON report, viewport PNG and exported files in the folder identified by last-test.txt.

~~~powershell
Set-Location "$env:LOCALAPPDATA\Programs\Outpace\App-0.19.116-preview.6"
$env:MCCAD_DESKTOP = '1'
& .\Python\python.exe -B -X utf8 -m mccad.desktop_check
& .\Python\python.exe -B -X utf8 desktop\windows\check.py
& .\Python\python.exe -B -X utf8 desktop\windows\sources_check.py
& .\Python\python.exe -B -X utf8 desktop\windows\qualify.py
$process = Start-Process .\Outpace.exe -ArgumentList '--smoke-test' -PassThru -Wait
$process.ExitCode
$test = Get-Content "$env:LOCALAPPDATA\Outpace\last-test.txt" -Raw
Get-Content "$test\report.json"
~~~

## Release scope

The WebView2 test checks the connected Codex account before exercising a local plate, drawings, project history, print layout, guide, interactive simulator and CAD exports. Test live AI turns separately. Check for updates in Projects queries public Windows releases on GitHub. Updates require a manual download and installation.

Use History to compare variations on the main design branch. Drawings exports shop PDFs and part sections. Motion checks a joint trajectory. Electrical supports cable routing. Plate arranges selected parts for 3MF export. Project sharing can sync approved repositories automatically while the app is running and idle. Enable it separately on each device. Disconnecting the GitHub account pauses sync.

The Windows UI differs from the native Mac canvases. Some advanced operations require Tools, a separate client or an external application. The preview has no Windows signature or automatic installer. Check the release test report for provider, hardware and integration coverage.
