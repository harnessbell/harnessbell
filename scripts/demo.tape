# VHS demo script for harnessbell
# Run with: vhs scripts/demo.tape

Output docs/demo.gif
Set Shell "zsh"
Set FontSize 15
Set Width 1000
Set Height 600
Set Theme "Catppuccin Mocha"
Set Padding 20

Type "# 1. Inspect detected AI coding CLIs and install additive hooks"
Enter
Sleep 600ms
Type "harnessbell hooks status"
Enter
Sleep 1500ms

Type "# 2. Run an agent task with single-flight locking & completion webhook"
Enter
Sleep 600ms
Type "harnessbell run --task-id FEAT-42 --task-title 'Add OAuth callback tests' -- echo 'All 18 tests passed'"
Enter
Sleep 1500ms

Type "# 3. Check live processes or recover orphaned runs"
Enter
Sleep 600ms
Type "harnessbell ps"
Enter
Sleep 1200ms
Type "harnessbell recover --dry-run"
Enter
Sleep 1500ms
