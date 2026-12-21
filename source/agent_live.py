"""User-only Qt local pipe for a narrow set of interactive controls, no file or cloud input."""
import json,os,hashlib
from collections import Counter
from PySide6.QtCore import QTimer
from PySide6.QtNetwork import QLocalServer,QLocalSocket
from agent_protocol import VERSION,SCHEMA,check,Problem,readable_error,choose

def pipe_name():
    owner=os.environ['LOCALAPPDATA'].casefold().encode()
    return 'YingXuAgent1_'+hashlib.sha256(owner).hexdigest()[:24]

def lease(main,packet):
    """The window stays open and yields its writer slot until the CLI process releases its lock."""
    import verify_media as vm,dreama_c as c
    from PySide6.QtCore import QLockFile
    from PySide6.QtWidgets import QApplication
    check(packet.get('version')==VERSION and isinstance(packet.get('base'),str) and
          os.path.normcase(packet['base'])==os.path.normcase(str(vm.HOME)) and
          packet.get('command') in ('repair','rescan','collect','split','probe','preview','enhance','replace','refresh','resume','restore'),
          'INCOMPATIBLE','请使用同一套映序窗口和 CLI。')
    check(not (main.busy or main.preparing or main.render_wait or main.queue and not main.queue.done
               or QApplication.activeModalWidget() or not main.isEnabled()),
          'APP_BUSY','当前映序窗口仍有任务或对话框。','用 ui status 核对，稍后重试。',retry=True)
    lock=QLockFile(str(c.ROOT/'yingxu.agent.lock'))
    lock.setStaleLockTime(0)
    def owner_pid():
        # PySide returns (pid,host,app); some bindings prepend a success flag.
        info=lock.getLockInfo()
        return info[-3] if info and len(info)>=3 else 0
    pid=owner_pid()
    check(pid>0 and pid==packet.get('pid'),'APP_BUSY','CLI 操作已退出。',retry=True)
    timer=QTimer(main)
    old=main.windowTitle()
    def release():
        if owner_pid()==pid:
            if not lock.tryLock(0):return
            lock.unlock()
        timer.stop();timer.deleteLater()
        main.busy=False;main.setEnabled(True);main.setWindowTitle(old)
        main.watch_folder()
    timer.timeout.connect(release)
    main.motion.pause();main.busy=True;main.setEnabled(False)
    main.setWindowTitle(old+'   ·   Agent 正在处理 '+packet['command'])
    timer.start(400)
    return dict(lease=pid)

def handle(m,request):
    import timeline_catalog as tc
    from PySide6.QtWidgets import QApplication
    if isinstance(request,dict) and request.get('schema')==SCHEMA and request.get('operation')=='lease':
        return lease(m,request)
    check(isinstance(request,dict) and request.get('schema')==SCHEMA and
          set(request)<=dict.fromkeys(['schema','operation','episodes','apply']).keys(),'PROTOCOL','无效请求。')
    op=request.get('operation')
    check(op in ('status','home','episode','pause','resume'),'UNKNOWN_ACTION','不支持此窗口操作。')
    queue=m.queue
    active=bool(queue and not queue.done)
    busy=bool(m.busy or m.preparing or m.render_wait or QApplication.activeModalWidget())
    def status():
        info=dict(version=VERSION,project=str(m.folder or ''),busy=busy,episode=tc.display(m,m.ep),
                  active=active,view='home' if m.pages.currentWidget()==m.home else 'gallery' if m.pages.currentWidget()==m.gallery else 'review')
        if active:
            info.update(paused=queue.run.paused,batch=queue.path.stem,
                        counts=dict(Counter(x.status for x in queue.run.items)))
        return info
    if op=='status':return status()
    check(not busy,'UI_BUSY','映序正在执行操作或有对话框。','先查询 ui status，稍后重试。',retry=True)
    apply=request.get('apply') is True
    if op in ('pause','resume'):
        check(active and not (queue.exiting or queue.stop_requested or queue.expired or queue.save_issue),
              'QUEUE_UNAVAILABLE','没有可切换的活动队列。','请检查队列及账号状态。')
        if apply and queue.run.paused!=(op=='pause'):queue.pause()
    elif op=='home':
        if apply:m.nav(m.home)
    else:
        check(request.get('episodes'),'BAD_SCOPE','需要提供一个集数。')
        labels={e:(m.meta or {}).get('_tabs',{}).get(e,{}).get('episodes',[e]) for e in m.stats if e}
        keys=choose(labels,request['episodes'])
        check(len(keys)==1,'AMBIGUOUS','请选择单条可识别的时间线。')
        if apply:m.open_episode(keys[0])
    return dict(status(),operation=op,applied=apply)

def listen(main):
    server=QLocalServer(main)
    server.setSocketOptions(QLocalServer.UserAccessOption)
    server.setMaxPendingConnections(4)
    if not server.listen(pipe_name()):return False
    def connect(client):
        client.setReadBufferSize(2049)
        client.disconnected.connect(client.deleteLater)
        timer=QTimer(client);timer.setSingleShot(True)
        timer.timeout.connect(client.abort);timer.start(4000)
        def read():
            if client.bytesAvailable()>2048:client.abort();return
            if not client.canReadLine() or client.property('consumed'):return
            client.setProperty('consumed',True)
            try:reply={'data':handle(main,json.loads(bytes(client.readLine())))}
            except Exception as e:reply={'error':readable_error(e)}
            client.write(json.dumps(reply,ensure_ascii=True).encode()+b'\n')
            client.flush();client.disconnectFromServer()
        client.readyRead.connect(read)
        read()
    def accept():
        while server.hasPendingConnections():connect(server.nextPendingConnection())
    server.newConnection.connect(accept)
    main.agent_server=server
    return True

def claim(command):
    import verify_media as vm
    data=request('lease',version=VERSION,base=str(vm.HOME),pid=os.getpid(),command=command)
    check(data.get('lease')==os.getpid(),'APP_BUSY','未能确认空闲的映序窗口。',retry=True)

def request(operation,episodes=None,apply=False,**extra):
    sock=QLocalSocket()
    sock.connectToServer(pipe_name())
    check(sock.waitForConnected(1200),'UI_OFFLINE','没有连接到当前用户的映序窗口。','启动 5.7 版窗口，或直接使用独立 CLI 命令。')
    packet=dict(schema=SCHEMA,operation=operation,episodes=episodes,apply=apply,**extra)
    sock.write(json.dumps(packet).encode()+b'\n');sock.flush()
    if not sock.canReadLine():sock.waitForReadyRead(4500)
    check(sock.canReadLine(),'UI_TIMEOUT','窗口未及时响应。','执行 ui status 核实状态，不要重复切换。')
    result=json.loads(bytes(sock.readLine()));sock.abort()
    if 'error' in result:
        error=Problem('UI_ERROR','窗口操作失败。');error.info=result['error'];raise error
    return result['data']
