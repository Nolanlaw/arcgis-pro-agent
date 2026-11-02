using System.Collections.Concurrent;
using System.ComponentModel;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Text.Json;
using System.Text.RegularExpressions;
using System.Windows;
using System.Windows.Automation;
using Microsoft.Extensions.Logging.Abstractions;

namespace ProConnector;

// Capture only the bound HWND with the MIT WgcSharp Windows.Graphics.Capture
// backend. PrintWindow changes Pro's WPF/DirectX rendering and is not used.
internal static class WindowInteractions
{
    private sealed record Focus(string RuntimeId,string AutomationId,string ControlType,string Name,string Digest);
    private sealed record Frame(DateTimeOffset Created,int Pid,string Instance,string Project,nint Hwnd,RectI WindowBounds,RectI Bounds,uint Dpi,Focus? Focus);
    private static readonly ConcurrentDictionary<string,Frame> Frames = new();
    private static readonly Regex Sensitive = new("password|secret|token|credential|验证码|密码|密钥",RegexOptions.IgnoreCase);
    private const int MaxPng = 4*1024*1024;

    internal static Task<object> CaptureAsync(JsonElement r) => Task.Run<object>(() => {
        using var dpi = new DpiScope();
        ProTools.GuardProject(r);
        var pid=ProTools.I(r,"processId");
        using var process=Process.GetProcessById(pid);
        var hwnd=ProTools.Optional(r,"windowHandle") is string text ? (nint)long.Parse(text,CultureInfo.InvariantCulture) : process.MainWindowHandle;
        var bounds=CheckWindow(hwnd,pid);
        var windowDpi=GetDpiForWindow(hwnd);
        var focusBefore=ReadFocus(pid);
        if(bounds.Width<=0||bounds.Height<=0||(long)bounds.Width*bounds.Height>20000000)throw new InvalidOperationException("UI_CAPTURE_SIZE: invalid or excessive window size");
        var hasVisibleBounds=DwmGetWindowAttribute(hwnd,9,out var visibleBounds,Marshal.SizeOf<RectI>())==0;
        var imageBounds=bounds;
        byte[] png;
        using(var bitmap=WgcSharp.WgcBackend.Capture(hwnd,3000,NullLogger.Instance)
            ??throw new InvalidOperationException("UI_CAPTURE_FAILED: WGC produced no frame")) {
            if(bitmap.Width!=bounds.Width||bitmap.Height!=bounds.Height) {
                if(!hasVisibleBounds||bitmap.Width!=visibleBounds.Width||bitmap.Height!=visibleBounds.Height)
                    throw new InvalidOperationException("UI_CAPTURE_SIZE: WGC frame does not match window or DWM bounds; capture again");
                imageBounds=visibleBounds;
            }
            var buffer=new byte[checked(bitmap.Width*bitmap.Height*4)];
            var locked=bitmap.LockBits(new System.Drawing.Rectangle(0,0,bitmap.Width,bitmap.Height),
                System.Drawing.Imaging.ImageLockMode.ReadOnly,System.Drawing.Imaging.PixelFormat.Format32bppArgb);
            try {
                for(var row=0;row<bitmap.Height;row++)
                    Marshal.Copy(locked.Scan0+row*locked.Stride,buffer,row*bitmap.Width*4,bitmap.Width*4);
            } finally {bitmap.UnlockBits(locked);}
            long sum=0,sumSquares=0,count=0;
            var stride=Math.Max(4,(buffer.Length/100000)/4*4);
            for(var i=0;i<buffer.Length;i+=stride){var v=(buffer[i]+buffer[i+1]+buffer[i+2])/3;sum+=v;sumSquares+=(long)v*v;count++;}
            var variance=(double)sumSquares/count-Math.Pow((double)sum/count,2);
            if(variance<0.5)throw new InvalidOperationException("UI_CAPTURE_BLANK: window renderer produced a blank/uniform image; no valid frame was issued");
            using var stream=new MemoryStream();bitmap.Save(stream,System.Drawing.Imaging.ImageFormat.Png);png=stream.ToArray();
            if(png.Length>MaxPng)throw new InvalidOperationException("UI_CAPTURE_SIZE: PNG exceeds 4 MiB; use a smaller target window");
        }
        ProTools.GuardProject(r);
        var after=CheckWindow(hwnd,pid);
        if(after!=bounds||GetDpiForWindow(hwnd)!=windowDpi)throw new InvalidOperationException("STALE_UI_WINDOW: window moved or DPI changed during capture");
        foreach(var old in Frames.Where(p=>DateTimeOffset.UtcNow-p.Value.Created>TimeSpan.FromSeconds(30)).ToArray())Frames.TryRemove(old.Key,out _);
        while(Frames.Count>=8)Frames.TryRemove(Frames.OrderBy(p=>p.Value.Created).First().Key,out _);
        var id=Guid.NewGuid().ToString("N");
        var focusAfter=ReadFocus(pid);
        var focus=focusBefore?.Digest==focusAfter?.Digest?focusAfter:null;
        var centerHitTest=ObservePoint(new PointI(imageBounds.Left+imageBounds.Width/2,imageBounds.Top+imageBounds.Height/2));
        Frames[id]=new Frame(DateTimeOffset.UtcNow,pid,ProTools.S(r,"expectedInstance"),ProTools.S(r,"expectedProject"),hwnd,bounds,imageBounds,windowDpi,focus);
        return new {frameId=id,windowHandle=hwnd.ToInt64().ToString(CultureInfo.InvariantCulture),
            bounds=new {left=imageBounds.Left,top=imageBounds.Top,width=imageBounds.Width,height=imageBounds.Height},dpi=windowDpi,
            windowBounds=new {left=bounds.Left,top=bounds.Top,width=bounds.Width,height=bounds.Height},
            width=imageBounds.Width,height=imageBounds.Height,pngBase64=Convert.ToBase64String(png),expiresInSeconds=30,
            focus=focus==null?null:new{runtimeId=focus.RuntimeId,automationId=focus.AutomationId,controlType=focus.ControlType,name=focus.Name},centerHitTest,
            captureStatus="captured_requires_visual_readback",captureMethod="WindowsGraphicsCapture_CreateForWindow",
            note="Physical pixels relative to the returned image bounds of this HWND only. Inspect the rendered map; a nonblank capture alone does not verify the result."};
    });

    internal static Task<object> ActAsync(JsonElement r) => Task.Run<object>(() => {
        using var dpi=new DpiScope();
        ProTools.Confirm(r);ProTools.GuardProject(r);
        var id=ProTools.S(r,"frameId");
        if(!Frames.TryGetValue(id,out var frame)||DateTimeOffset.UtcNow-frame.Created>TimeSpan.FromSeconds(30))throw new InvalidOperationException("STALE_UI_FRAME: capture this window again");
        if(frame.Pid!=ProTools.I(r,"processId")||frame.Instance!=ProTools.S(r,"expectedInstance")||frame.Project!=ProTools.S(r,"expectedProject"))throw new InvalidOperationException("STALE_UI_INSTANCE: frame belongs to a different instance/project");
        ValidateFrame(frame);
        var verb=ProTools.S(r,"verb");
        var inputs=new List<Input>();
        var pointerPath=new List<PointI>();
        if(new[]{"click","double_click","right_click","drag","scroll"}.Contains(verb)) {
            var x=ProTools.I(r,"x",-1);var y=ProTools.I(r,"y",-1);
            var point=CheckPoint(frame,x,y);
            pointerPath.Add(point);
            if(verb=="scroll") {
                var delta=ProTools.I(r,"delta");if(delta==0||Math.Abs((long)delta)>12000)throw new ArgumentException("Invalid scroll delta");
                inputs.Add(Mouse(0,0,0x0800,unchecked((uint)delta)));
            } else {
                var right=verb=="right_click";
                inputs.Add(Mouse(0,0,right?0x0008u:0x0002u));
                if(verb=="drag") {
                    var end=CheckPoint(frame,ProTools.I(r,"endX",-1),ProTools.I(r,"endY",-1));
                    for(var n=1;n<=24;n++)pointerPath.Add(new PointI(point.X+(end.X-point.X)*n/24,point.Y+(end.Y-point.Y)*n/24));
                }
                inputs.Add(Mouse(0,0,right?0x0010u:0x0004u));
                if(verb=="double_click"){inputs.Add(Mouse(0,0,0x0002));inputs.Add(Mouse(0,0,0x0004));}
            }
        } else if(verb=="key"||verb=="text") {
            ValidateFocus(frame);
            if(verb=="text") {
                var text=ProTools.S(r,"text");if(text.Length is <1 or >8192)throw new ArgumentException("Text length must be 1..8192");
                foreach(var c in text){inputs.Add(Key(0,c,0x0004));inputs.Add(Key(0,c,0x0004|0x0002));}
            } else AddKey(inputs,ProTools.S(r,"key"));
        } else throw new ArgumentException("Unsupported window input verb");
        var operation=ProTools.S(r,"operationKey");
        if(!ProTools.UiResults.TryAdd(operation,new{state="submitted",executionStatus="submitted"}))throw new InvalidOperationException("UI operation key already exists; reconcile get_ui_result");
        try {
            ProTools.GuardProject(r);ValidateFrame(frame);
            if(verb is "key" or "text")ValidateFocus(frame);
            foreach(var key in new[]{0x01,0x02,0x04,0x10,0x11,0x12,0x1B,0x5B,0x5C})if((GetAsyncKeyState(key)&0x8000)!=0)throw new InvalidOperationException("UI_INPUT_BUSY: a mouse button, modifier, or Escape is already held");
            if(!Frames.TryRemove(id,out _))throw new InvalidOperationException("STALE_UI_FRAME: this frame was already consumed");
            uint sent=0;
            string? interrupted=null;
            if(pointerPath.Count>0) {
                // Use physical points throughout. SendInput's normalized
                // virtual-desktop coordinates can map to a different display
                // surface in a scaled/remote session. Verify the actual cursor
                // before pressing a button, and let the host consume each move.
                var leftHeld=false;
                try {
                    MovePhysical(frame,pointerPath[0]);sent++;
                    if(verb=="drag") {
                        var down=SendInput(1,new[]{inputs[0]},Marshal.SizeOf<Input>());
                        sent+=down;leftHeld=down==1;
                        if(down!=1)throw new InvalidOperationException("UI_INPUT_PARTIAL: drag start was not inserted");
                        Thread.Sleep(16);
                        foreach(var destination in pointerPath.Skip(1)){MovePhysical(frame,destination);sent++;Thread.Sleep(8);}
                        var released=SendInput(1,new[]{inputs[^1]},Marshal.SizeOf<Input>());
                        sent+=released;leftHeld=released!=1;
                    } else {
                        // MovePhysical checked the physical hit and foreground
                        // after moving; no arbitrary window is activated here.
                        sent+=SendInput((uint)inputs.Count,inputs.ToArray(),Marshal.SizeOf<Input>());
                    }
                } catch(Exception ex){interrupted=ex.Message;}
                finally {if(leftHeld)SendInput(1,new[]{Mouse(0,0,0x0004)},Marshal.SizeOf<Input>());}
            } else sent=SendInput((uint)inputs.Count,inputs.ToArray(),Marshal.SizeOf<Input>());
            var requested=inputs.Count+pointerPath.Count;
            if(sent!=requested||interrupted!=null) {
                // Release only buttons/modifiers this batch could have pressed.
                var releases=inputs.Where(i=>i.Type==1&&(i.Data.Key.Flags&2)==0).Select(i=>Key(i.Data.Key.VirtualKey,i.Data.Key.Scan,i.Data.Key.Flags|2)).ToList();
                if(verb is "click" or "double_click" or "drag")releases.Add(Mouse(0,0,0x0004));
                if(verb=="right_click")releases.Add(Mouse(0,0,0x0010));
                if(releases.Count>0)SendInput((uint)releases.Count,releases.ToArray(),Marshal.SizeOf<Input>());
                var unknown=new{uiOperationKey=operation,state="outcome_unknown",executionStatus="unknown",sent,requested,error=interrupted,resultVerified=false,note="Partial input injection; inspect the existing UI/data before any new action. No automatic replay."};
                ProTools.UiResults[operation]=unknown;return unknown;
            }
            var cursorKnown=GetPhysicalCursorPos(out var cursor);
            var value=new{uiOperationKey=operation,state="completed",executionStatus="succeeded",verb,frameId=id,resultVerified=false,
                pointerPosition=cursorKnown?new{x=cursor.X,y=cursor.Y}:null,
                note="Input batch sent to the freshly checked foreground Pro window. Inspect a new image and actual data; input completion is not business verification."};
            ProTools.UiResults[operation]=value;return value;
        } catch(Exception ex){ProTools.UiResults[operation]=new{state="failed",executionStatus="failed",error=ex.Message};throw;}
    });

    private static RectI CheckWindow(nint hwnd,int pid) {
        if(hwnd==0||!IsWindow(hwnd))throw new InvalidOperationException("UI_WINDOW_MISSING");
        GetWindowThreadProcessId(hwnd,out var actual);
        if(actual!=pid||GetAncestor(hwnd,2)!=hwnd)throw new InvalidOperationException("UI_WINDOW_MISMATCH: choose a top-level window of the bound Pro process");
        if(IsIconic(hwnd))throw new InvalidOperationException("UI_WINDOW_MINIMIZED: restore this window before capture/input");
        if(!GetWindowRect(hwnd,out var rect))throw new Win32Exception(Marshal.GetLastWin32Error(),"GetWindowRect");
        return rect;
    }
    private static void ValidateFrame(Frame frame) {
        if(DateTimeOffset.UtcNow-frame.Created>TimeSpan.FromSeconds(30))throw new InvalidOperationException("STALE_UI_FRAME: capture again");
        if(CheckWindow(frame.Hwnd,frame.Pid)!=frame.WindowBounds||GetDpiForWindow(frame.Hwnd)!=frame.Dpi)throw new InvalidOperationException("STALE_UI_WINDOW: bounds or DPI changed; capture again");
        if(!IsWindowEnabled(frame.Hwnd)||GetAncestor(GetForegroundWindow(),2)!=frame.Hwnd)throw new InvalidOperationException("UI_FOREGROUND_MISMATCH: target window must already be foreground; no activation was attempted");
    }
    private static PointI CheckPoint(Frame frame,int x,int y) {
        if(x<0||y<0||x>=frame.Bounds.Width||y>=frame.Bounds.Height)throw new ArgumentException("Point must stay inside the captured window");
        var point=new PointI(frame.Bounds.Left+x,frame.Bounds.Top+y);
        var hit=WindowFromPhysicalPoint(point);GetWindowThreadProcessId(hit,out var pid);
        if(pid!=frame.Pid||GetAncestor(hit,2)!=frame.Hwnd)throw new InvalidOperationException("UI_POINT_OBSCURED: target point belongs to another window");
        var element=AutomationElement.FromPoint(new Point(point.X,point.Y));
        if(element!=null) {
            // Pro's GraphicViewRendererWindowClass can be visible through the
            // HWND tree while managed UIA point lookup returns the desktop.
            // Resolve that exact Win32 hit only for the actual desktop result;
            // a different application's element remains a hard rejection.
            if(element.Current.NativeWindowHandle==GetDesktopWindow().ToInt64()) {
                var hosted=AutomationElement.FromHandle(hit);
                if(hosted==null||hosted.Current.ProcessId!=frame.Pid||!hosted.Current.BoundingRectangle.Contains(new Point(point.X,point.Y)))
                    throw new InvalidOperationException("UI_POINT_OBSCURED: hosted window identity or physical bounds changed");
                element=hosted;
            }
            if(element.Current.ProcessId!=frame.Pid)throw new InvalidOperationException("UI_POINT_OBSCURED: automation target changed; "+JsonSerializer.Serialize(ObservePoint(point)));
            CheckSensitive(element);
        }
        return point;
    }
    private static object ObservePoint(PointI point) {
        var hwnd=WindowFromPhysicalPoint(point);GetWindowThreadProcessId(hwnd,out var pid);
        try {
            var element=AutomationElement.FromPoint(new Point(point.X,point.Y));
            var current=element?.Current;
            return new{x=point.X,y=point.Y,windowHandle=hwnd.ToInt64().ToString(),windowProcessId=pid,
                automationProcessId=current?.ProcessId,automationWindowHandle=current?.NativeWindowHandle,
                automationClass=current?.ClassName,automationBounds=current==null?null:new double[]{current.Value.BoundingRectangle.X,current.Value.BoundingRectangle.Y,current.Value.BoundingRectangle.Width,current.Value.BoundingRectangle.Height}};
        }catch(Exception ex){return new{x=point.X,y=point.Y,windowHandle=hwnd.ToInt64().ToString(),windowProcessId=pid,automationError=ex.GetType().Name};}
    }
    private static void CheckSensitive(AutomationElement element) {
        var c=element.Current;
        if(c.IsPassword||Sensitive.IsMatch(c.AutomationId+" "+c.Name))throw new InvalidOperationException("Credential controls require direct user input");
    }
    private static Focus? ReadFocus(int pid) {
        try {
            var element=AutomationElement.FocusedElement;
            if(element==null)return null;
            var c=element.Current;
            if(c.ProcessId!=pid||!c.IsEnabled||c.IsPassword||Sensitive.IsMatch(c.AutomationId+" "+c.Name))return null;
            var runtime=string.Join(".",element.GetRuntimeId());
            string? value=null;
            if(element.TryGetCurrentPattern(ValuePattern.Pattern,out var pattern))value=((ValuePattern)pattern).Current.Value;
            var digest=ProTools.Hash(JsonSerializer.Serialize(new{runtime,c.AutomationId,c.ControlType.ProgrammaticName,c.Name,value}));
            return new Focus(runtime,c.AutomationId,c.ControlType.ProgrammaticName,c.Name.Length>256?c.Name[..256]:c.Name,digest);
        } catch(ElementNotAvailableException){return null;}
    }
    private static void ValidateFocus(Frame frame) {
        if(frame.Focus==null)throw new InvalidOperationException("UI_FOCUS_MISSING: capture after focusing the intended Pro control");
        var current=ReadFocus(frame.Pid);
        if(current==null||current.Digest!=frame.Focus.Digest)throw new InvalidOperationException("UI_FOCUS_MISMATCH: the focused control or its value changed since capture");
    }
    private static void MovePhysical(Frame frame,PointI point) {
        void CheckDestination() {
            if((GetAsyncKeyState(0x1B)&0x8000)!=0)throw new InvalidOperationException("UI_INPUT_CANCELLED: Escape pressed; stop this input");
            if(!IsWindowEnabled(frame.Hwnd)||GetAncestor(GetForegroundWindow(),2)!=frame.Hwnd)
                throw new InvalidOperationException("UI_FOREGROUND_MISMATCH: no further motion sent");
            var hit=WindowFromPhysicalPoint(point);GetWindowThreadProcessId(hit,out var pid);
            if(pid!=frame.Pid||GetAncestor(hit,2)!=frame.Hwnd)throw new InvalidOperationException("UI_POINT_OBSCURED: no further motion sent");
        }
        CheckDestination();
        if(!SetPhysicalCursorPos(point.X,point.Y))throw new Win32Exception(Marshal.GetLastWin32Error(),"SetPhysicalCursorPos");
        if(!GetPhysicalCursorPos(out var actual)||Math.Abs(actual.X-point.X)>1||Math.Abs(actual.Y-point.Y)>1)
            throw new InvalidOperationException("UI_POINTER_MISMATCH: physical pointer did not reach the checked point; no button pressed");
        CheckDestination();
    }
    private static void AddKey(List<Input> inputs,string name) {
        var keys=new Dictionary<string,ushort>{{"ENTER",13},{"ESC",27},{"TAB",9},{"SPACE",32},{"BACKSPACE",8},{"DELETE",46},{"LEFT",37},{"RIGHT",39},{"UP",38},{"DOWN",40},{"HOME",36},{"END",35}};
        ushort modifier=0,key;
        if(name=="SHIFT_TAB"){modifier=16;key=9;}
        else if(name is "CTRL_A" or "CTRL_Z" or "CTRL_Y"){modifier=17;key=(ushort)name[^1];}
        else if(!keys.TryGetValue(name,out key))throw new ArgumentException("Unsupported key");
        if(modifier!=0)inputs.Add(Key(modifier,0,0));
        var extended=name is "DELETE" or "LEFT" or "RIGHT" or "UP" or "DOWN" or "HOME" or "END"?1u:0u;
        inputs.Add(Key(key,0,extended));inputs.Add(Key(key,0,extended|2));
        if(modifier!=0)inputs.Add(Key(modifier,0,2));
    }
    private static Input Mouse(int x,int y,uint flags,uint data=0)=>new(){Type=0,Data=new InputUnion{Mouse=new MouseInput{X=x,Y=y,Flags=flags,Data=data}}};
    private static Input Key(ushort key,ushort scan,uint flags)=>new(){Type=1,Data=new InputUnion{Key=new KeyInput{VirtualKey=key,Scan=scan,Flags=flags}}};
    internal static double[]? NativeBounds(nint hwnd,int expectedPid) {
        if(hwnd==0||!IsWindow(hwnd))return null;
        GetWindowThreadProcessId(hwnd,out var pid);
        if(pid!=expectedPid||!GetWindowRect(hwnd,out var rect))return null;
        return new double[]{rect.Left,rect.Top,rect.Width,rect.Height};
    }
    internal sealed class DpiScope:IDisposable {
        private readonly nint before;
        internal DpiScope(){before=SetThreadDpiAwarenessContext((nint)(-4));if(before==0)throw new Win32Exception(Marshal.GetLastWin32Error(),"UI_DPI_CONTEXT_FAILED");}
        public void Dispose(){SetThreadDpiAwarenessContext(before);}
    }
    [StructLayout(LayoutKind.Sequential)]private record struct RectI(int Left,int Top,int Right,int Bottom){internal int Width=>Right-Left;internal int Height=>Bottom-Top;}
    [StructLayout(LayoutKind.Sequential)]private record struct PointI(int X,int Y);
    [StructLayout(LayoutKind.Sequential)]private struct Input {public uint Type;public InputUnion Data;}
    [StructLayout(LayoutKind.Explicit)]private struct InputUnion {[FieldOffset(0)]public MouseInput Mouse;[FieldOffset(0)]public KeyInput Key;}
    [StructLayout(LayoutKind.Sequential)]private struct MouseInput {public int X,Y;public uint Data,Flags,Time;public nuint Extra;}
    [StructLayout(LayoutKind.Sequential)]private struct KeyInput {public ushort VirtualKey,Scan;public uint Flags,Time;public nuint Extra;}
    [DllImport("user32.dll",SetLastError=true)]private static extern nint SetThreadDpiAwarenessContext(nint value);
    [DllImport("user32.dll")]private static extern bool IsWindow(nint hwnd);
    [DllImport("user32.dll")]private static extern bool IsIconic(nint hwnd);
    [DllImport("user32.dll")]private static extern bool IsWindowEnabled(nint hwnd);
    [DllImport("user32.dll")]private static extern nint GetForegroundWindow();
    [DllImport("user32.dll")]private static extern nint GetDesktopWindow();
    [DllImport("user32.dll")]private static extern nint GetAncestor(nint hwnd,uint flags);
    [DllImport("user32.dll")]private static extern uint GetWindowThreadProcessId(nint hwnd,out uint processId);
    [DllImport("user32.dll",SetLastError=true)]private static extern bool GetWindowRect(nint hwnd,out RectI rect);
    [DllImport("user32.dll")]private static extern uint GetDpiForWindow(nint hwnd);
    [DllImport("user32.dll")]private static extern nint WindowFromPhysicalPoint(PointI point);
    [DllImport("user32.dll")]private static extern bool GetPhysicalCursorPos(out PointI point);
    [DllImport("user32.dll",SetLastError=true)]private static extern bool SetPhysicalCursorPos(int x,int y);
    [DllImport("user32.dll")]private static extern short GetAsyncKeyState(int key);
    [DllImport("user32.dll",SetLastError=true)]private static extern uint SendInput(uint count,Input[] inputs,int size);
    [DllImport("dwmapi.dll")]private static extern int DwmGetWindowAttribute(nint hwnd,uint attribute,out RectI rect,int size);
}
