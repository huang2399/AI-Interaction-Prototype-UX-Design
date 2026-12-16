# set_default_mic.ps1
# Set the Bluetooth headset "Hands-Free" (microphone) endpoint as the Windows
# default input device, so browser Web Speech API captures from it without the
# user opening Sound settings. ASCII-only strings for PS 5.1 encoding safety.
# All COM interop lives in C# (via Add-Type) -> robust, no PS COM casting.
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File set_default_mic.ps1           -> auto set
#   powershell -ExecutionPolicy Bypass -File set_default_mic.ps1 -List     -> list devices
#   powershell -ExecutionPolicy Bypass -File set_default_mic.ps1 -Name "x" -> by name
param(
  [switch]$List,
  [string]$Name = ""
)

$ErrorActionPreference = "Stop"

Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;

namespace AudioSwitch
{
    public enum EDataFlow { eRender = 0, eCapture = 1, eAll = 2 }
    public enum ERole { eConsole = 0, eMultimedia = 1, eCommunications = 2 }

    [Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IMMDeviceEnumerator
    {
        int EnumAudioEndpoints(EDataFlow dataFlow, int dwStateMask, out IntPtr ppDevices);
        int GetDefaultAudioEndpoint(EDataFlow dataFlow, ERole role, out IntPtr ppEndpoint);
        int GetDevice(string pwstrId, out IntPtr ppDevice);
        int RegisterEndpointNotificationCallback(IntPtr pClient);
        int UnregisterEndpointNotificationCallback(IntPtr pClient);
    }

    [Guid("0BD7A1BE-7A1A-44DB-8397-CC5392387B5E"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IMMDeviceCollection
    {
        int GetCount(out uint pcDevices);
        int Item(uint nDevice, out IntPtr ppDevice);
    }

    [Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IMMDevice
    {
        int Activate(ref Guid iid, int dwClsCtx, IntPtr pActivationParams, out IntPtr ppInterface);
        int OpenPropertyStore(int stgmAccess, out IntPtr ppProperties);
        int GetId(out IntPtr ppstrId);
        int GetState(out int pdwState);
    }

    [Guid("886d8eeb-8cf2-4446-8d02-cdba1dbdcf99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IPropertyStore
    {
        int GetCount(out int cProps);
        int GetAt(int iProp, out PROPERTYKEY pk);
        int GetValue(ref PROPERTYKEY pk, out PROPVARIANT pv);
        int SetValue(ref PROPERTYKEY pk, ref PROPVARIANT pv);
        int Commit();
    }

    [StructLayout(LayoutKind.Sequential)]
    struct PROPERTYKEY { public Guid fmtid; public uint pid; }

    [StructLayout(LayoutKind.Sequential)]
    struct PROPVARIANT
    {
        public ushort vt; public ushort wReserved1; public ushort wReserved2; public ushort wReserved3;
        public IntPtr pwszVal;
    }

    [Guid("F8679F50-850A-41CF-9C72-430F290290C8"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IPolicyConfig
    {
        int GetVersion();
        int GetEndpointName(string wz, out IntPtr ppszName, out uint pnSize);
        int SetEndpointName(string wz, string pwszName);
        int SetEndpointVisibility(string wz, int fVisible);
        int GetMute(string wz, EDataFlow e, out int pnMute);
        int SetMute(string wz, EDataFlow e, int nMute);
        int GetVolume(string wz, EDataFlow e, out int pnVolume);
        int SetVolume(string wz, EDataFlow e, int nVolume);
        int GetDefaultEndpoint(out IntPtr ppDevice, int nRole);
        int SetDefaultEndpoint(string wszDeviceId, ERole eRole);
        int SetEndpointIsDefault(string wszDeviceId, uint dwRole);
    }

    public class DeviceInfo
    {
        public string Name;
        public string Id;
        public bool IsDefault;
    }

    public static class AudioApi
    {
        static readonly Guid CLSID_ENUM = new Guid("BCDE0395-E52F-467C-8E3D-C4579291692E");
        static readonly Guid CLSID_POLICY = new Guid("870AF99C-171D-4F9E-AF0D-E63DF40C2BC9");
        static readonly Guid PKEY_FRIENDLY = new Guid("A45C254E-DF1C-4EFD-8020-67D150ECA8F5");

        static IMMDeviceEnumerator NewEnum()
        {
            return (IMMDeviceEnumerator)Activator.CreateInstance(Type.GetTypeFromCLSID(CLSID_ENUM));
        }
        static IPolicyConfig NewPolicy()
        {
            return (IPolicyConfig)Activator.CreateInstance(Type.GetTypeFromCLSID(CLSID_POLICY));
        }

        [DllImport("ole32.dll")]
        static extern int PropVariantClear(ref PROPVARIANT pvar);

        static string FriendlyName(IMMDevice dev, string id)
        {
            IntPtr psPtr = IntPtr.Zero;
            string name = "(unknown)";
            try {
                if (dev.OpenPropertyStore(0, out psPtr) == 0 && psPtr != IntPtr.Zero) {
                    IPropertyStore ps = (IPropertyStore)Marshal.GetObjectForIUnknown(psPtr);
                    PROPERTYKEY pk = new PROPERTYKEY { fmtid = PKEY_FRIENDLY, pid = 2 };
                    PROPVARIANT pv = new PROPVARIANT();
                    try {
                        if (ps.GetValue(ref pk, out pv) == 0 && pv.vt == 31 && pv.pwszVal != IntPtr.Zero) // VT_LPWSTR = 31
                            name = Marshal.PtrToStringUni(pv.pwszVal);
                    } finally { PropVariantClear(ref pv); }
                }
            } catch {} finally { if (psPtr != IntPtr.Zero) Marshal.Release(psPtr); }

            // Fallback: endpoint id looks like "{0.0.1.00000000}.{GUID}"; the friendly
            // name also lives in HKLM MMDevices ...\{GUID}\Properties as REG_SZ.
            if (name == "(unknown)" && !string.IsNullOrEmpty(id)) {
                try {
                    int dot = id.LastIndexOf('.');
                    string guid = dot >= 0 ? id.Substring(dot + 1).Trim('{', '}') : id.Trim('{', '}');
                    string baseKey = @"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Windows\CurrentVersion\MMDevices\Audio\";
                    foreach (string flow in new[]{ "Capture", "Render" }) {
                        string k = baseKey + flow + "\\\\{" + guid + "}\\Properties";
                        object v = Microsoft.Win32.Registry.GetValue(k, "{a45c254e-df1c-4efd-8020-67d150eca8f5},2", null);
                        if (v != null && v.ToString().Length > 0) { name = v.ToString(); break; }
                    }
                } catch {}
            }
            return name;
        }

        static string DefaultId(EDataFlow flow)
        {
            IMMDeviceEnumerator e = NewEnum();
            IntPtr dev = IntPtr.Zero;
            try {
                if (e.GetDefaultAudioEndpoint(flow, ERole.eCommunications, out dev) != 0 || dev == IntPtr.Zero) return "";
                IMMDevice d = (IMMDevice)Marshal.GetObjectForIUnknown(dev);
                IntPtr idp = IntPtr.Zero;
                try { if (d.GetId(out idp) == 0 && idp != IntPtr.Zero) return Marshal.PtrToStringUni(idp); }
                finally { if (idp != IntPtr.Zero) Marshal.FreeCoTaskMem(idp); }
            } catch {} finally { if (dev != IntPtr.Zero) Marshal.Release(dev); }
            return "";
        }

        public static DeviceInfo[] ListDevices(EDataFlow flow)
        {
            var result = new System.Collections.Generic.List<DeviceInfo>();
            IMMDeviceEnumerator e = NewEnum();
            IntPtr collPtr = IntPtr.Zero;
            try {
                if (e.EnumAudioEndpoints(flow, 1, out collPtr) != 0 || collPtr == IntPtr.Zero) return result.ToArray();
                IMMDeviceCollection coll = (IMMDeviceCollection)Marshal.GetObjectForIUnknown(collPtr);
                uint count = 0; coll.GetCount(out count);
                string defId = DefaultId(flow);
                for (uint i = 0; i < count; i++) {
                    IntPtr devPtr = IntPtr.Zero;
                    if (coll.Item(i, out devPtr) != 0 || devPtr == IntPtr.Zero) continue;
                    try {
                        IMMDevice d = (IMMDevice)Marshal.GetObjectForIUnknown(devPtr);
                        IntPtr idp = IntPtr.Zero; string id = "";
                        try { if (d.GetId(out idp) == 0 && idp != IntPtr.Zero) id = Marshal.PtrToStringUni(idp); }
                        finally { if (idp != IntPtr.Zero) Marshal.FreeCoTaskMem(idp); }
                        result.Add(new DeviceInfo { Name = FriendlyName(d, id), Id = id, IsDefault = (id == defId) });
                    } catch {} finally { Marshal.Release(devPtr); }
                }
            } catch {} finally { if (collPtr != IntPtr.Zero) Marshal.Release(collPtr); }
            return result.ToArray();
        }

        // returns: 0 ok, 2 no target, 3 partial fail
        public static int SetDefault(EDataFlow flow, string namePattern, out string status)
        {
            var devices = ListDevices(flow);
            DeviceInfo target = null;
            if (!string.IsNullOrEmpty(namePattern)) {
                foreach (var d in devices)
                    if (d.Name.IndexOf(namePattern, StringComparison.OrdinalIgnoreCase) >= 0) { target = d; break; }
            } else {
                foreach (var d in devices)
                    if (System.Text.RegularExpressions.Regex.IsMatch(d.Name, "Hands[- ]?Free|免提", System.Text.RegularExpressions.RegexOptions.IgnoreCase)) { target = d; break; }
                if (target == null)
                    foreach (var d in devices)
                        if (System.Text.RegularExpressions.Regex.IsMatch(d.Name, "TWS|Bluetooth", System.Text.RegularExpressions.RegexOptions.IgnoreCase)) { target = d; break; }
            }
            if (target == null) { status = "NO_TARGET"; return 2; }

            try {
                IPolicyConfig pc = NewPolicy();
                foreach (ERole role in new[]{ ERole.eConsole, ERole.eMultimedia, ERole.eCommunications }) {
                    int hr = pc.SetDefaultEndpoint(target.Id, role);
                    if (hr != 0) { status = "PARTIAL role=" + role + " hr=0x" + hr.ToString("X8"); return 3; }
                }
            } catch (Exception ex) { status = "ERR " + ex.Message; return 3; }
            status = "OK:" + target.Name;
            return 0;
        }
    }
}
'@ -ErrorAction Stop

if ($List) {
    $caps = [AudioSwitch.AudioApi]::ListDevices([AudioSwitch.EDataFlow]::eCapture)
    foreach ($d in $caps) {
        $mark = if ($d.IsDefault) { "*DEFAULT*" } else { "" }
        Write-Output ("IN : " + $d.Name + " " + $mark)
    }
    $ren = [AudioSwitch.AudioApi]::ListDevices([AudioSwitch.EDataFlow]::eRender)
    foreach ($d in $ren) {
        $mark = if ($d.IsDefault) { "*DEFAULT*" } else { "" }
        Write-Output ("OUT: " + $d.Name + " " + $mark)
    }
    exit 0
}

$status = ""
$code = [AudioSwitch.AudioApi]::SetDefault([AudioSwitch.EDataFlow]::eCapture, $Name, [ref]$status)
Write-Output ($code.ToString() + "|" + $status)
exit $code
