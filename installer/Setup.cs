using System;
using System.IO;
using System.IO.Compression;
using System.Diagnostics;
using System.Collections.Generic;
using System.Security.Cryptography;
using System.Net;
using System.Text;
using System.Web.Script.Serialization;
using System.Reflection;
using System.Threading;

[assembly:AssemblyVersion("6.0.0.0")]
[assembly:AssemblyProduct("映序")]
[assembly:AssemblyDescription("映序 · 当前用户部署与自检")]

internal static class Setup {
    const string Version = "6.0.0";
    const string Package = "https://github.com/777wish/yingxu/releases/download/v6.0.0/Yingxu-6.0.0-Windows-x64-with-CLI.zip";
    const string Expected = "6a1e5868a69f9fa3d8e4b89fdf93cdd846c1ff824fc2b851d95b65c6c7ce092b";
    const string Gui = "映序_6.0.0_Windows_x64.exe";
    const string Cli = "yingxu.exe";
    static readonly Dictionary<string,string> Files = new Dictionary<string,string> {
        { Gui, "ad028569b3d2b4677f7a19cee1338bb6023f6940d00060eea4c76f97eebcfc86" },
        { Cli, "ae8fe6df3a753f639da97d97868cbe60f4b0a45775112d5175540a0d5a580296" },
        { "映序 CLI 使用说明.md", "7e8a003ccbb9e23546d7bcc7f9f85c7c0c0ba62d23125846788d42300c1b3bd1" },
        { "yingxu-agent/SKILL.md", "82312e348d07457e6a39c3f9c83b45b1aa15285cf6f51dce7d48e356acf0517c" },
        { "yingxu-agent/agents/openai.yaml", "7a15bc30ec81693fb440fcc7a4f5a17bf7eb531c383fcd698b618a3a1f2a5707" }
    };
    static readonly JavaScriptSerializer Json = new JavaScriptSerializer();
    static void Require(bool ok, string reason) { if (!ok) throw new InvalidOperationException(reason); }
    static bool Same(string a, string b) { return String.Equals(a, b, StringComparison.OrdinalIgnoreCase); }
    static string Env(string name) { return Environment.GetEnvironmentVariable(name); }
    static bool Matches(Stream s, string expected) {
        using (var h=SHA256.Create()) return Same(BitConverter.ToString(h.ComputeHash(s)).Replace("-",""),expected);
    }
    static bool Matches(string path, string expected) {
        if (!File.Exists(path)) return false;
        using (var s=File.OpenRead(path)) return Matches(s,expected);
    }
    static void CheckPath(string path) {
        for (string cur=Path.GetFullPath(path); !String.IsNullOrEmpty(cur); cur=Path.GetDirectoryName(cur)) {
            if (File.Exists(cur) || Directory.Exists(cur))
                Require((File.GetAttributes(cur)&FileAttributes.ReparsePoint)==0,"Redirected destination: "+cur);
        }
    }
    static void Stage(Dictionary<string,List<string>> missing, string name, string root) {
        string path=Path.Combine(root,name.Replace('/',Path.DirectorySeparatorChar));
        CheckPath(path);
        if (Matches(path,Files[name])) return;
        Require(!File.Exists(path) && !Directory.Exists(path),"Different existing file preserved: "+path);
        if (!missing.ContainsKey(name)) missing[name]=new List<string>();
        missing[name].Add(path);
    }
    static void Extract(ZipArchiveEntry entry, string path) {
        CheckPath(path);
        string parent=Path.GetDirectoryName(path);
        Directory.CreateDirectory(parent);
        string tmp=Path.Combine(parent,Guid.NewGuid().ToString("N")+".part");
        bool created=false;
        try {
            using (var output=File.Open(tmp,FileMode.CreateNew,FileAccess.Write,FileShare.None)) {
                created=true;
                using(var input=entry.Open()) input.CopyTo(output);
            }
            Require(Matches(tmp,Files[entry.FullName]),"Verification failed: "+entry.FullName);
            File.Move(tmp,path);
            created=false;
        } finally { if (created) File.Delete(tmp); }
    }
    static void Download(string file) {
        ServicePointManager.SecurityProtocol=SecurityProtocolType.Tls12;
        for (int n=0;;n++) {
            try {
                using (var client=new WebClient()) {
                    client.Headers[HttpRequestHeader.UserAgent]="Yingxu-Setup/"+Version;
                    client.DownloadFile(Package,file);
                }
                return;
            } catch (WebException) { if (n>=2) throw; Thread.Sleep(1500*(n+1)); }
        }
    }
    static void Install(string archive, Dictionary<string,List<string>> missing) {
        if (missing.Count==0) return;
        bool temporary=String.IsNullOrEmpty(archive);
        if (temporary) archive=Path.GetTempFileName();
        try {
            if (temporary) Download(archive);
            using (var source=File.OpenRead(archive)) {
                Require(Matches(source,Expected),"Release ZIP SHA256 mismatch.");
                source.Position=0;
                using(var zip=new ZipArchive(source,ZipArchiveMode.Read,false,Encoding.UTF8)) {
                    foreach (var pair in missing) {
                        var entry=zip.GetEntry(pair.Key);
                        Require(entry!=null,"Missing ZIP entry: "+pair.Key);
                        foreach (string path in pair.Value) Extract(entry,path);
                    }
                }
            }
        } finally { if (temporary) File.Delete(archive); }
    }
    static IDictionary<string,object> Check(string exe, string action) {
        var start=new ProcessStartInfo(exe,action) {
            WorkingDirectory=Path.GetDirectoryName(exe),UseShellExecute=false,CreateNoWindow=true,
            RedirectStandardOutput=true, StandardOutputEncoding=Encoding.UTF8
        };
        using (var process=Process.Start(start)) {
            var result=process.StandardOutput.ReadToEndAsync();
            Require(process.WaitForExit(90000),"Timed out: "+action);
            Require(process.ExitCode==0,"CLI check failed: "+action);
            var obj=Json.Deserialize<Dictionary<string,object>>(result.Result);
            Require((bool)obj["ok"] && (string)obj["version"]==Version && (string)obj["schema"]=="yingxu/1",
                    "Unexpected CLI response: "+action);
            return (IDictionary<string,object>)obj["data"];
        }
    }
    static object Deploy(string archive, string lab) {
        Require(Environment.Is64BitOperatingSystem,"Windows x64 required.");
        string desktop=Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
        if (lab!=null) {
            lab=Path.GetFullPath(lab);
            foreach (string name in new[]{"LOCALAPPDATA","APPDATA","CODEX_HOME"}) {
                string sub=Path.Combine(lab,name);
                Directory.CreateDirectory(sub);
                Environment.SetEnvironmentVariable(name,sub);
            }
            desktop=Path.Combine(lab,"Desktop");
            Directory.CreateDirectory(desktop);
        }
        string codex=Env("CODEX_HOME");
        if (String.IsNullOrWhiteSpace(codex)) codex=Path.Combine(Env("USERPROFILE"),".codex");
        Require(Path.IsPathRooted(codex) && Path.IsPathRooted(desktop),"Profile not available.");
        string skills=Path.Combine(codex,"skills");
        string dir=Path.Combine(Env("LOCALAPPDATA"),"Programs","Yingxu",Version);
        string gui=Path.Combine(dir,Gui), cli=Path.Combine(dir,Cli);
        string link=Path.Combine(desktop,"映序.lnk");
        dynamic shell=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell",true));
        bool local=false;
        if (File.Exists(link)) {
            dynamic previous=shell.CreateShortcut(link);
            string old=previous.TargetPath;
            // Leave a working local edition and its separate archive paths in place.
            if (String.IsNullOrEmpty((string)previous.Arguments) && Path.IsPathRooted(old)
                && !old.StartsWith(@"\\") && Matches(old,"c01c2d7676ebede305a97dff9e4d75b43764138ff3c83dfddbd849a6c340e73a")
                && Matches(Path.Combine(Path.GetDirectoryName(old),Cli),"0d0499ffffbc75f9bdd695bb95ecbb1cd206235f3daae77d518443cd8f3f8d25")) {
                local=true; dir=Path.GetDirectoryName(old); gui=old; cli=Path.Combine(dir,Cli);
            } else if (!Same(old,gui) || !String.IsNullOrEmpty((string)previous.Arguments)) {
                link=Path.Combine(desktop,"映序 "+Version+".lnk");
            }
        }
        if (File.Exists(link)) {
            dynamic existing=shell.CreateShortcut(link);
            Require(Same((string)existing.TargetPath,gui) && String.IsNullOrEmpty((string)existing.Arguments),
                    "Existing shortcut preserved: "+link);
        }
        var missing=new Dictionary<string,List<string>>();
        foreach(string name in Files.Keys) {
            if (!local) Stage(missing,name,dir);
            if (name.StartsWith("yingxu-agent/")) Stage(missing,name,skills);
        }
        Install(archive,missing);
        Check(cli,"version");
        var health=Check(cli,"doctor");
        bool newLink=!File.Exists(link);
        if (newLink) {
            dynamic shortcut=shell.CreateShortcut(link);
            shortcut.TargetPath=gui;
            shortcut.WorkingDirectory=dir;
            shortcut.IconLocation=gui+",0";
            shortcut.Save();
        }
        Require(Same((string)shell.CreateShortcut(link).TargetPath,gui),"Shortcut verification failed.");
        return new { ok=true, version=Version, edition=local?"local":"release",
            result=missing.Count>0 || newLink?"installed":"verified", cli=cli, shortcut=link,
            skill=Path.Combine(skills,"yingxu-agent","SKILL.md"),doctor="ok",
            jianyingDetected=!String.IsNullOrEmpty(Convert.ToString(health["jianying"])),accountVerified=health["verified"] };
    }
    [STAThread] static int Main(string[] args) {
        Console.OutputEncoding=new UTF8Encoding(false);
        try {
            string archive=null, lab=null;
            for (int i=0;i<args.Length;i+=2) {
                Require(i+1<args.Length,"Expected --archive FILE or --sandbox DIRECTORY.");
                if (args[i]=="--archive") archive=Path.GetFullPath(args[i+1]);
                else if (args[i]=="--sandbox") lab=Path.GetFullPath(args[i+1]);
                else throw new ArgumentException("Unknown option.");
            }
            using (var gate=new Mutex(false,@"Local\YingxuPerUserSetup570")) {
                try { Require(gate.WaitOne(0),"Setup is already running."); } catch (AbandonedMutexException) {}
                try { Console.WriteLine(Json.Serialize(Deploy(archive,lab))); }
                finally { gate.ReleaseMutex(); }
            }
            return 0;
        } catch (Exception e) {
            Console.WriteLine(Json.Serialize(new {ok=false,error=e.Message}));
            return 1;
        }
    }
}
