# Outpace for Windows

This x64 desktop preview uses the existing Python CAD, chat, project, simulator and MCP modules, the Rust model compiler and the shared offline study renderer. A Windows Forms host owns the file pickers and the JSON line connection to the embedded runtime. The local WebView2 workspace uses Three.js. The installer contains the runtime, Windows wheels, design examples, solver modules and UI.

## Install and run

Run Outpace-Setup-x64.exe as a regular Windows 11 user with Edge WebView2 installed. Allow at least 2 GB for setup and additional space for projects. For a public release, check the publisher signature before running setup. Start Outpace from the Start menu. A project can be opened through the Projects picker or by passing its absolute path to Outpace.exe. Startup requires a working AI connection. Direct OpenAI API access works without a local AI client. The ChatGPT path checks the local Codex login and an authenticated usage request on every launch. For separate API billing choose **ChatGPT → Use an OpenAI API key**, then follow the [key setup instructions](../../docs/connect-agent.md#use-your-own-api-key). A saved API key is checked against the selected model on launch. Claude Code and Antigravity require an explicit short test message. If verification fails, retry or sign in from the connection screen. The offline plate exercise is available inside a verified session.

On first launch, choose **Use my ChatGPT subscription** to sign in through Codex, or **Use an API key provided by my team** for direct OpenAI billing. A personal project key works too. Paste it only into the app and select **Activate API billing**. Returning users can switch through **AI connection → Switch account**. If a key is active, choose **Manage API key → Remove key** before switching to the subscription.

For [personal project sync](../../docs/distribution-sharing.md), open **Shared projects**, connect GitHub and turn on **Sync all my projects across Mac and Windows**. Use the same GitHub account and setting on each computer. On Mac this setting is under **GitHub projects**. Keep Outpace running on the original computer for automatic approval. ChatGPT sign-in alone does not connect your library.

Select a thumbnail in **Projects** to expand its chats. Select a project name to open it. Outpace uses saved CAD and STEP geometry for thumbnails. Open a newly synced STEP assembly once to build its local preview.

You can work in another project while a chat generates CAD. The project list shows which chats are working or ready. Use **Stop** on a project row to stop only that project. Escape stops the current operation when the project list is closed. The engine saves completed previews while the model works. Inspect the saved results before sending another message. Disconnect in AI connection forgets Outpace’s preference. It leaves the Windows provider signed in.

* Programs live under <code>%LOCALAPPDATA%\Programs\Outpace\App-0.19.116-preview.19</code>. Each version uses a separate application directory. Start a new window from the Start menu after installation. Close older windows after saving drafts. Close the same version before reinstalling it.
* Project data lives under <code>%LOCALAPPDATA%\Outpace\Workspace</code>. Use Save a copy for the current applied native revision and Files for the displayed artifacts. Native files contain design history. Back up the workspace separately for chats and attachments.
* The bundled Outpace-MCP.cmd launches the desktop MCP server on stdio with the same workspace. Give this access only to a trusted local client. The Tools tab is an advanced direct interface to the server. Read each tool's description and check the arguments before execution.
* Uninstall through Windows Settings. User workspaces and test results remain outside the program directory.

## Working with a design

* Use Options to compare approaches from a saved brief or inspect generated CAD previews side by side.
* Choose Assembly guide from the model or open Make. Numbered orange arrows identify features. Dark arrows show a planned straight approach. Use Show fitted to inspect the result. Preparation & limits includes fabrication and safety information. Regenerate older guides to request callouts.
* Purchasing compares batch sizes and lets you enter supplier information, refresh prices and export comparisons. Manual quotes and route overrides last for the session. Manufacturing prepares local files for review. Check the process, material and dimensions before fabrication.
* Use the arrows above the model to revisit CAD checkpoints. Changes compares the previous saved geometry with the current version. Select a part to isolate it or replay a recorded load test from its chat message.
* History → Subsystems and copies starts a separate design chat. Submit a version from that chat to make it available for an assembly check in the parent. Work in parallel prepares an editable request for multiple proposals. Sending it may use multiple AI calls.
* In Tools, set up printer software or inspect a team workshop before importing its equipment. In Files, open prepared prints in Bambu Studio or PreForm. Sending a supported build to a Formlabs queue requires a separate confirmation.
* Click the preview number in the footer to check for updates. Save any drafts before choosing Install and restart. Signed updates install on exit by default. Select notification only or turn off background checks at any time.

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
Set-Location "$env:LOCALAPPDATA\Programs\Outpace\App-0.19.116-preview.19"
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

### Live guide test

Run this separately in a build with the guide test. It sends one live AI request using the connected account. The default smoke test uses a local exercise. The live test opens every workspace tab, generates instructions from an unapplied preview with Agent mode off, checks the draft and CAD, and verifies that reopening the project restores the illustrated guide. It steps through Make, checks the rendered pixels and CAD copies for each page, tests the part and navigation thumbnails, and switches between placement and fitted views where the guide gives an approach direction.

~~~powershell
$env:OUTPACE_TEST_GUIDE = '1'
try {
    $process = Start-Process .\Outpace.exe -ArgumentList '--smoke-test' -PassThru -Wait
    $test = Get-Content "$env:LOCALAPPDATA\Outpace\last-test.txt" -Raw
    if ($process.ExitCode -ne 0) { throw (Get-Content "$test\failure.txt" -Raw) }
    Get-Content "$test\report.json"
} finally {
    Remove-Item Env:\OUTPACE_TEST_GUIDE
}
~~~

## Release scope

The WebView2 test checks the connected Codex account before exercising a local plate, drawings, project history, print layout, guide, interactive simulator and CAD exports. Test live AI turns separately. Open Updates on the connection screen or in Projects. By default Outpace checks GitHub at launch and every six hours, subject to a six-hour cooldown. Preview 15 downloads verified updates in the background by default and installs them when the window closes. Existing notification and manual settings are preserved. Cancel a pending update there before closing. You can also turn off automatic checks. Older versions without the updater need one manual installation.

Use History to create branches from the saved revision, switch conversations, preview a merge and apply the result. The main branch also has version comparisons. Use the client setup panel to verify an external MCP client. A read-only handoff returns its reply to the originating chat. Optional Git repository inspection requires Git on PATH. Drawings exports shop PDFs and part sections. Motion checks a joint trajectory. Electrical supports cable routing. Plate arranges selected parts for 3MF export. Project sharing can sync approved repositories automatically while the app is running and idle. Enable it separately on each device. Disconnecting the GitHub account pauses sync.

The Windows UI differs from the native Mac canvases. Some advanced operations require Tools, a separate client or an external application. Check the release test report for provider, hardware and integration coverage.

## Verify the Windows update signing key

The update manifest and the two Windows executable signatures have separate roles. KMS signs the manifest that installed Outpace clients verify. Windows checks the publisher through Authenticode.

The release account uses a dedicated Outpace key generated inside KMS in us-west-2, with key spec ECC_NIST_EDWARDS25519, usage SIGN_VERIFY and alias alias/outpace/windows-update. Keep the Grotto keys and policies separate. Scope publisher access to kms:GetPublicKey and kms:Sign on the dedicated key ARN. Restrict signing to ED25519_SHA_512 and RAW. Provision the key separately from publishing.

Before a release, inspect the account and key ARN, then read the public key with the AWS CLI profile for that account.

~~~sh
aws sts get-caller-identity --profile "$PROFILE"
aws kms describe-key --profile "$PROFILE" --region us-west-2 --key-id alias/outpace/windows-update
python desktop/windows/sign_update.py --kms-profile "$PROFILE" --show-kms-pin
~~~

Compare the output with desktop/windows/update.pub. Preview 10 was the first test build with this KMS public key. Preview 9 and earlier require a manual installation to migrate. Future key rotations require a reviewed transition for existing clients. Never replace a pin automatically in response to a mismatch.

## Sign and publish a Windows update

1. On a trusted Windows signing host with SignTool, run the following after build.cmd and before packaging. Supply the thumbprint of a code signing certificate available to the signing account.

   ~~~powershell
   .\desktop\windows\sign.ps1 -File .\Outpace.exe -Thumbprint $thumbprint
   ~~~

2. Package that signed executable. Run the same script against Outpace-Setup-x64.exe. Both steps require a trusted timestamped signature. Confirm both files pass verification on a clean Windows machine. The separate -TestOnly path is for disposable, untrusted test certificates. Never distribute test builds or add their certificates to trusted roots.
3. On the publisher Mac, sign the final installer bytes with the separate update key.

   ~~~sh
   python desktop/windows/sign_update.py --kms-profile "$PROFILE" --installer "$BUILD/Outpace-Setup-x64.exe" --version 0.19.116-preview.19
   ~~~

   Use the exact packaged version. The publisher verifies the KMS public key against desktop/windows/update.pub, signs the manifest with the resolved key ARN and verifies the result locally before writing output. An AWS error stops signing. Use a clean release directory to avoid mixing manifests from earlier builds. Windows clients need no AWS credentials.

   The release signer requires an explicit --kms-profile. For local tests only, --initialize requires both a separate --key and a separate --pin. Keep all private keys outside the checkout.
4. Upload the final installer and its matching .sha256 and .update.json files together under the corresponding GitHub release tag (for example, windows-v0.19.116-preview.19). Verify the published bytes. The client checks the signed product, version, size and SHA-256, then rechecks the file before silent installation. Stable builds skip previews.

For isolated QA use an independent --key and --pin. Exercise discovery and staging against a test feed, confirm the production pin rejects its manifest, corrupt a staged installer and verify rejection. Restore the exact signed bytes, apply from the preceding version and check the registered version, Start menu target, existing projects and pending file cleanup.
