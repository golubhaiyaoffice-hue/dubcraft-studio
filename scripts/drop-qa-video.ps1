param([int]$AppProcess, [string]$Video)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
Add-Type -ReferencedAssemblies System.Windows.Forms,System.Drawing -TypeDefinition @"
using System;
using System.Diagnostics;
using System.Drawing;
using System.Collections.Specialized;
using System.Threading;
using System.Windows.Forms;
using System.Runtime.InteropServices;

public static class FileDropCheck {
    [DllImport("user32.dll")] static extern IntPtr WindowFromPoint(Point p);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr w, out uint pid);
    [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr w, out Bounds rect);
    [DllImport("user32.dll")] static extern short GetAsyncKeyState(int key);
    [DllImport("user32.dll")] static extern void mouse_event(uint flags, uint dx, uint dy, uint data, UIntPtr extra);
    [StructLayout(LayoutKind.Sequential)] struct Bounds { public int left, top, right, bottom; }
    public static void Drop(int pid, string path) {
        if(Application.OleRequired() != ApartmentState.STA) throw new InvalidOperationException("QA drag requires STA");
        var process = Process.GetProcessById(pid);
        var handle = process.MainWindowHandle;
        Bounds bounds;
        if (handle == IntPtr.Zero || !GetWindowRect(handle, out bounds))
            throw new InvalidOperationException("QA window unavailable");
        var at = new Point(bounds.left + (bounds.right-bounds.left)*2/3, bounds.top + (bounds.bottom-bounds.top)/3);
        uint over;
        GetWindowThreadProcessId(WindowFromPoint(at), out over);
        if (over != pid) throw new InvalidOperationException("QA drop target obscured");
        var file = new DataObject();
        var files=new StringCollection(); files.Add(path); file.SetFileDropList(files);
        var previous = Cursor.Position;
        if (GetAsyncKeyState(1)<0 || GetAsyncKeyState(2)<0) throw new InvalidOperationException("Release mouse buttons first");
        using (var source = new Form()) {
            source.Text="DubForge file-drop test";
            source.StartPosition=FormStartPosition.Manual;
            source.FormBorderStyle=FormBorderStyle.None;
            source.Size=new Size(140,50);
            source.Location=new Point(at.X-175,at.Y-25);
            source.TopMost=true;
            source.ShowInTaskbar=false;
            var from = new Point(at.X-100,at.Y);
            var result=DragDropEffects.None;
            var aborted=false;
            source.Shown += (sender,e) => {
                source.Activate();
                var move=new Thread(() => {
                    Thread.Sleep(200);
                    Cursor.Position=from;
                    uint owner;
                    GetWindowThreadProcessId(WindowFromPoint(from),out owner);
                    if(owner!=Process.GetCurrentProcess().Id) {
                        aborted=true;
                        source.BeginInvoke(new Action(source.Close));
                        return;
                    }
                    mouse_event(2,0,0,0,UIntPtr.Zero);
                    try {
                        for(int i=1;i<=20;i++){
                            Thread.Sleep(50);
                            if(Math.Abs(Cursor.Position.Y-at.Y)>6) {aborted=true; break;}
                            Cursor.Position=new Point(from.X + i*5,at.Y);
                        }
                        Thread.Sleep(150);
                    } finally { mouse_event(4,0,0,0,UIntPtr.Zero); }
                });
                move.IsBackground=true;
                move.Start();
            };
            source.MouseDown += (sender,e) => {
                source.Capture=false;
                result=source.DoDragDrop(file,DragDropEffects.Copy);
                source.Close();
            };
            source.QueryContinueDrag += (sender,e) => {
                if (aborted) e.Action=DragAction.Cancel;
                if (e.Action==DragAction.Drop) {
                    uint owner;
                    GetWindowThreadProcessId(WindowFromPoint(Cursor.Position),out owner);
                    if(owner!=pid) e.Action=DragAction.Cancel;
                }
            };
            try {Application.Run(source);}
            finally {
                if(Math.Abs(Cursor.Position.X-at.X)<5 && Math.Abs(Cursor.Position.Y-at.Y)<5) Cursor.Position=previous;
            }
            if(result!=DragDropEffects.Copy) throw new InvalidOperationException("Windows declined the QA video drop");
        }
    }
}
"@
$fixture = (Resolve-Path -LiteralPath $Video).Path
$fixtureRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../target/qa')).Path
$testApp = Get-CimInstance Win32_Process -Filter "ProcessId=$AppProcess"
if (!$fixture.StartsWith($fixtureRoot+'\',[StringComparison]::OrdinalIgnoreCase) -or $testApp.CommandLine -notlike '*--no-recover*--control*target\qa\studio-prefs*') {
    throw 'Expected the smoke test process and a disposable video'
}
Write-Output "Starting QA drag"
[FileDropCheck]::Drop($AppProcess,$fixture)
