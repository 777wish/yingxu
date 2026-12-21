using System;
using System.IO;
using System.Text;
using System.Drawing;
using System.Windows.Forms;
using System.Web.Script.Serialization;
using System.Threading.Tasks;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

class DreamaLogin : Form {
    const string Origin = "https://jzzm.duanju.com";
    readonly WebView2 browser = new WebView2();
    readonly JavaScriptSerializer json = new JavaScriptSerializer();
    readonly string appJs;
    readonly bool probe;
    readonly Label status = new Label();
    readonly Button connect = new Button();
    TaskCompletionSource<string> reply;
    string current;
    bool ready, active, closing;
    readonly TaskCompletionSource<bool> loaded = new TaskCompletionSource<bool>();
    [STAThread] static void Main(string[] args) {
        Console.InputEncoding = new UTF8Encoding(false);
        Console.OutputEncoding = new UTF8Encoding(false);
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        Application.Run(new DreamaLogin(args.Length==1 && args[0]=="--probe"));
    }
    DreamaLogin(bool test) {
        probe=test;
        using(var stream=typeof(DreamaLogin).Assembly.GetManifestResourceStream("site.js"))
        using(var r=new StreamReader(stream,Encoding.UTF8)) appJs=r.ReadToEnd();
        Text="剧梦登录   ·   jzzm.duanju.com";
        StartPosition=FormStartPosition.CenterScreen;
        Size=new Size(Math.Min(1150, Screen.PrimaryScreen.WorkingArea.Width-50), Math.Min(800, Screen.PrimaryScreen.WorkingArea.Height-60));
        Font=new Font("Microsoft YaHei UI",10);
        Panel bar=new Panel {Dock=DockStyle.Top, Height=52, BackColor=Color.FromArgb(35,36,39),Padding=new Padding(16,8,16,8)};
        status.Text="请在剧梦官网登录与本机 CLI 相同的账号，然后点右侧按钮";
        status.Dock=DockStyle.Fill;status.ForeColor=Color.White;status.TextAlign=ContentAlignment.MiddleLeft;
        connect.Text="已登录，连接";connect.Width=142;connect.BackColor=Color.FromArgb(244,190,98);
        connect.FlatStyle=FlatStyle.Flat;connect.Dock=DockStyle.Right;connect.Enabled=false;
        connect.Click+=async (s,e)=>await Verify();
        bar.Controls.Add(status);bar.Controls.Add(connect);
        browser.Dock=DockStyle.Fill; Controls.Add(browser);Controls.Add(bar);
        ShowInTaskbar=false;Opacity=0;
        Shown+=async (s,e)=>{Hide(); await Run();};
        FormClosing+=(s,e)=>{if(!closing){e.Cancel=true;if(active) EndLogin("{\"error\":\"cancel\"}");else Hide();}};
    }
    static new bool Site(string s) {
        Uri u;return Uri.TryCreate(s,UriKind.Absolute,out u) && u.GetLeftPart(UriPartial.Authority)==Origin;
    }
    void EndLogin(string value) {
        if(!active) return;
        active=false;Hide();Console.WriteLine(value);
    }
    async Task Verify() {
        if(!active || !ready || reply!=null)return;
        connect.Enabled=false;
        string res=await InvokeSite("{\"op\":\"me\"}");
        if(res.Contains("\"userId\""))EndLogin(res);
        else status.Text="还未连接，请完成登录后重试。如网页已改版，请关闭此窗口。";
        connect.Enabled=ready;
    }
    async Task<string> InvokeSite(string request) {
        if(!ready || !Site(browser.Source.AbsoluteUri) || reply!=null)return "{\"error\":\"login\"}";
        current=Guid.NewGuid().ToString("N");
        reply=new TaskCompletionSource<string>(TaskCreationOptions.RunContinuationsAsynchronously);
        try {
            string args=json.Serialize(json.DeserializeObject(request)).Replace("\u2028","\\u2028").Replace("\u2029","\\u2029");
            string code=appJs.Trim()+"('"+current+"',"+args+");void 0;";
            await browser.CoreWebView2.ExecuteScriptAsync(code);
            var winner=await Task.WhenAny(reply.Task,Task.Delay(35000));
            if(winner==reply.Task)return await reply.Task;
        } catch {} finally {current=null;reply=null;}
        return "{\"error\":\"timeout\"}";
    }
    async Task Run() {
        try {
            string profile=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"ShuoConform","DreamaWeb");
            if(probe)profile=Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"probe-profile");
            var environment=await CoreWebView2Environment.CreateAsync(null,profile);
            await browser.EnsureCoreWebView2Async(environment);
            var view=browser.CoreWebView2;
            view.Settings.AreDevToolsEnabled=false;
            view.Settings.AreHostObjectsAllowed=false;
            view.Settings.IsPasswordAutosaveEnabled=false;
            view.Settings.IsGeneralAutofillEnabled=false;
            view.NewWindowRequested+=(s,e)=>{e.Handled=true;if(Site(e.Uri))view.Navigate(e.Uri);};
            view.DownloadStarting+=(s,e)=>{e.Cancel=true;};
            view.NavigationStarting+=(s,e)=>{ready=false;connect.Enabled=false;};
            view.NavigationCompleted+=(s,e)=>{
                if(probe)Console.Error.WriteLine(new Uri(view.Source).GetLeftPart(UriPartial.Authority)+" "+e.WebErrorStatus+" "+e.IsSuccess);
                ready=e.IsSuccess && Site(view.Source);connect.Enabled=ready;
                if(ready) loaded.TrySetResult(true);
                if(!e.IsSuccess)status.Text="页面加载失败，请检查网络后按 Ctrl+R 刷新。";
            };
            view.WebMessageReceived+=(s,e)=>{
                if(reply==null || !Site(e.Source))return;
                try {
                    var obj=json.Deserialize<System.Collections.Generic.Dictionary<string,object>>(e.WebMessageAsJson);
                    if((string)obj["id"]==current)reply.TrySetResult(json.Serialize(obj["value"]));
                } catch {}
            };
            view.Navigate(Origin+"/");
            if(probe){
                await Task.WhenAny(loaded.Task,Task.Delay(18000));
                await Task.Delay(4500);
                Console.WriteLine(await InvokeSite("{\"op\":\"probe\"}"));
            } else {
                string line;
                while((line=await Task.Run(()=>Console.ReadLine()))!=null) {
                    if(line=="exit")break;
                    if(line=="login"){
                        active=true;Opacity=1;ShowInTaskbar=true;Show();Activate();
                    } else if(!active)Console.WriteLine(await InvokeSite(line));
                }
            }
        } catch {Console.WriteLine("{\"error\":\"webview\"}");}
        closing=true;Close();
    }
}
