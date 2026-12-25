# Helpers for the smoke test: act on the app's visible window as a person would.
#   size            print "x y width height" of the app's window
#   move            put it at 20 20, 960 x 700
#   keys <keys>     bring it to the front and type (WScript.Shell SendKeys notation)
#   close           ask it to close, like the title bar's X
#   titles          print the titles of the app's visible windows
param([string]$Action, [string]$Keys)

Add-Type @"
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Text;
public static class Win {
  public delegate bool Each(IntPtr h, IntPtr l);
  [DllImport("user32.dll")] static extern bool EnumWindows(Each f, IntPtr l);
  [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll")] public static extern bool MoveWindow(IntPtr h, int x, int y, int w, int ht, bool paint);
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h, uint msg, IntPtr w, IntPtr l);
  public struct RECT { public int Left, Top, Right, Bottom; }
  public static List<KeyValuePair<IntPtr, string>> Of(uint[] pids) {
    var found = new List<KeyValuePair<IntPtr, string>>();
    EnumWindows((h, l) => {
      uint pid; GetWindowThreadProcessId(h, out pid);
      if (Array.IndexOf(pids, pid) >= 0 && IsWindowVisible(h)) {
        var s = new StringBuilder(256); GetWindowText(h, s, 256);
        if (s.Length > 0) found.Add(new KeyValuePair<IntPtr, string>(h, s.ToString()));
      }
      return true;
    }, IntPtr.Zero);
    return found;
  }
}
"@

$ids = [uint32[]]@(Get-Process -Name Winnowbox -ErrorAction Stop | ForEach-Object Id)
$windows = [Win]::Of($ids)
if ($Action -eq "titles") { $windows | ForEach-Object Value; exit }
$main = $windows | Where-Object Value -eq "Winnowbox" | Select-Object -First 1
if (-not $main) { throw "no Winnowbox window" }
$h = $main.Key
switch ($Action) {
  "size" { $r = New-Object Win+RECT; [void][Win]::GetWindowRect($h, [ref]$r); "$($r.Left) $($r.Top) $($r.Right - $r.Left) $($r.Bottom - $r.Top)" }
  "move" { [void][Win]::MoveWindow($h, 20, 20, 960, 700, $true) }
  "close" { [void][Win]::PostMessage($h, 0x0010, [IntPtr]::Zero, [IntPtr]::Zero) }
  "keys" {
    $shell = New-Object -ComObject WScript.Shell
    [void]$shell.AppActivate([int]$ids[0]); [void][Win]::SetForegroundWindow($h); Start-Sleep -Milliseconds 500
    $shell.SendKeys($Keys)
  }
}
