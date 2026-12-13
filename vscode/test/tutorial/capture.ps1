# Saves a screenshot of the VS Code window that uses -UserDir (the tutorial's throwaway profile).
# The window is put on top without taking the keyboard focus, drawn into the image by Windows itself (so a
# notification over it is not in the picture), then let go.
param(
  [Parameter(Mandatory = $true)][string]$UserDir,
  [Parameter(Mandatory = $true)][string]$Out,
  [int]$X = 40, [int]$Y = 16, [int]$Width = 1800, [int]$Height = 1040,
  [int]$CropTop = 0,          # physical pixels cut from the top (the title bar)
  [int]$MaxWidth = 1440       # the saved image is scaled down to this width
)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
Add-Type -ReferencedAssemblies System.Drawing @'
using System;
using System.Runtime.InteropServices;
public static class Win {
  [StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left, Top, Right, Bottom; }
  [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int cmd);
  [DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr h, IntPtr after, int x, int y, int w, int hh, uint flags);
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
  [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr h, IntPtr hdc, uint flags);
  [DllImport("dwmapi.dll")] public static extern int DwmGetWindowAttribute(IntPtr h, int attr, out RECT r, int size);
}
'@
[Win]::SetProcessDPIAware() | Out-Null

$ids = Get-CimInstance Win32_Process -Filter "Name='Code.exe'" | Where-Object { $_.CommandLine -like "*$UserDir*" } | ForEach-Object { $_.ProcessId }
$proc = Get-Process -Id $ids -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowHandle -ne 0 } | Select-Object -First 1
if (-not $proc) { throw "no VS Code window uses $UserDir" }
$h = $proc.MainWindowHandle

$TOPMOST = [IntPtr](-1); $NOTOPMOST = [IntPtr](-2)
$NOACTIVATE = 0x10; $SHOWWINDOW = 0x40; $NOMOVE = 0x2; $NOSIZE = 0x1
[Win]::ShowWindow($h, 9) | Out-Null   # restore, if it was minimized or maximized
[Win]::SetWindowPos($h, $TOPMOST, $X, $Y, $Width, $Height, $NOACTIVATE -bor $SHOWWINDOW) | Out-Null
Start-Sleep -Milliseconds 2000         # let it paint
try {
  $r = New-Object Win+RECT
  [Win]::DwmGetWindowAttribute($h, 9, [ref]$r, [System.Runtime.InteropServices.Marshal]::SizeOf($r)) | Out-Null  # the visible frame
  $wr = New-Object Win+RECT
  [Win]::GetWindowRect($h, [ref]$wr) | Out-Null  # the frame with its invisible resize border
  $full = New-Object System.Drawing.Bitmap ($wr.Right - $wr.Left), ($wr.Bottom - $wr.Top)
  $g = [System.Drawing.Graphics]::FromImage($full)
  $hdc = $g.GetHdc()
  $drawn = [Win]::PrintWindow($h, $hdc, 2)  # PW_RENDERFULLCONTENT: what the window shows, not what is on the screen
  $g.ReleaseHdc($hdc); $g.Dispose()
  $w = $r.Right - $r.Left; $hh = $r.Bottom - $r.Top - $CropTop
  if ($drawn) {
    $bmp = $full.Clone((New-Object System.Drawing.Rectangle ($r.Left - $wr.Left), ($r.Top - $wr.Top + $CropTop), $w, $hh), $full.PixelFormat)
  } else {
    $bmp = New-Object System.Drawing.Bitmap $w, $hh
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.CopyFromScreen($r.Left, $r.Top + $CropTop, 0, 0, (New-Object System.Drawing.Size $w, $hh))
    $g.Dispose()
  }
  $full.Dispose()
} finally {
  [Win]::SetWindowPos($h, $NOTOPMOST, 0, 0, 0, 0, $NOMOVE -bor $NOSIZE -bor $NOACTIVATE) | Out-Null
}
if ($w -gt $MaxWidth) {
  $nh = [int]([math]::Round($hh * $MaxWidth / $w))
  $small = New-Object System.Drawing.Bitmap $MaxWidth, $nh
  $g = [System.Drawing.Graphics]::FromImage($small)
  $g.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
  $g.DrawImage($bmp, 0, 0, $MaxWidth, $nh)
  $g.Dispose(); $bmp.Dispose(); $bmp = $small
}
$bmp.Save($Out, [System.Drawing.Imaging.ImageFormat]::Png)
"saved $Out ($($bmp.Width)x$($bmp.Height))"
$bmp.Dispose()
