from skin import *
from PySide6.QtCore import QObject,QTimer
import workflows as flow
import path_review
from panels import Dialog
import enhance_ui as ui
from enhance_jobs import Jobs,message
import dreama_c as c
from collections import Counter
from verify_media import digest
from draft_names import draft_name
import time,bench,uuid,resume_queue,os,result_index

def remember_limit(main,value):
    if hasattr(main,'settings') and not os.getenv('JY_UI_TEST'):
        main.settings.setValue('cloudQueueLimit',value)

def preferred_limit(main):
    try:return max(0,int(main.settings.value('cloudQueueLimit',0)))
    except (AttributeError,TypeError,ValueError):return 0

class Submission(QWidget):
    def __init__(self,value=0,apply=None):
        super().__init__()
        h=QHBoxLayout(self);h.setContentsMargins(0,0,0,0);h.setSpacing(9)
        h.addWidget(label('提交方式',WHITE,13,True))
        self.policy=ui.ModeCombo()
        self.policy.addItems(['自动 · 跟随剧梦','自定义上限'])
        self.policy.setMinimumWidth(148);h.addWidget(self.policy)
        self.limit=QSpinBox();self.limit.setRange(1,999999)
        self.limit.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.limit.setValue(value or 10);self.limit.setSuffix(' 条')
        self.limit.setAccessibleName('本批同时排队和增强的最大条数')
        self.limit.setMinimumWidth(104);h.addWidget(self.limit)
        self.message=label('',DIM,12)
        self.message.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        h.addWidget(self.message,1)
        self.current=value;self.apply=None
        if apply:
            def save():
                self.current=self.value()
                apply(self.current)
                self.refresh()
            self.apply=btn('应用',None,save,'soft')
            h.addWidget(self.apply)
        self.policy.setCurrentIndex(int(bool(value)))
        self.policy.currentIndexChanged.connect(self.refresh)
        self.limit.valueChanged.connect(self.refresh)
        self.refresh()
    def value(self):
        return self.limit.value() if self.policy.currentIndex() else 0
    def refresh(self,*_):
        n=self.value()
        self.limit.setVisible(bool(n))
        self.message.setText('本批云端排队和增强合计最多 '+str(n)+' 条。' if n else '按剧梦名额连续提交，队列满时自动等待。')
        self.message.setToolTip(self.message.text()+' 调低上限不会取消已提交的任务。')
        if self.apply is not None:self.apply.setEnabled(n!=self.current)

def title(x):
    return bench.short(x.name)

target_paths=path_review.targets

def shown_status(x):
    if x.status=='待提交':return '本地待提交'
    if x.status=='增强中':
        if x.detail=='排队中':return '剧梦排队中'
        if x.detail=='增强中':return '增强中'
        return '剧梦已接收'
    return x.status

def table_rows(items,table,price=None,check=False):
    table.blockSignals(True);table.setRowCount(len(items))
    for i,x in enumerate(items):
        if check:
            item=QTableWidgetItem()
            item.setFlags(Qt.ItemIsEnabled|Qt.ItemIsSelectable)
            if x.eligible():
                item.setFlags(item.flags()|Qt.ItemIsUserCheckable)
                item.setCheckState(Qt.Checked if x.evidence.startswith(("时间线已确认","导出","轨道","剪映外链","剪映副本","多条时间线共用","核实后另存")) or x.status=="可回套" else Qt.Unchecked)
            table.setItem(i,0,item)
        location=draft_name(x.folder) if x.folder else (x.clip.kind if x.clip else '—')
        if x.replacement and not x.folder:location=x.target.parent.name or str(x.target.parent)
        values=[title(x),location,x.evidence or '—',shown_status(x)]
        if price:values+=[str(x.price(price)) if x.price(price) else '—']
        for j,v in enumerate(values):
            shade=WHITE if j==0 else DIM
            if j==3:shade=SEA if x.status in ("已保存","可回套","已回套","可预检") else AMBER if x.status in ("需核对","待整理","等待释放") else BLUE
            cell=brush(v,shade)
            cell.setToolTip('\n'.join(map(str,filter(None,[x.name,x.status,x.detail,*target_paths(x),x.hd or (x.clip.dest if x.clip else None)]))))
            table.setItem(i,j+int(check),cell)
    table.blockSignals(False)

class Select(Dialog):
    def __init__(self,parent,items,auto=None):
        super().__init__(parent,"智能超分",890);self.resize(890,min(678,QApplication.primaryScreen().availableGeometry().height()-70))
        self.items=items
        self.l.addWidget(label("核对本次范围",WHITE,19,True))
        stats=Counter(x.status for x in items)
        self.sub("    ·    ".join(f"{k} {n}" for k,n in stats.items()))
        self.sub("「剪映外链」和「导出外链」是剪映实际读取的外部文件。选中一行可查看路径。未确认、已回套的条目不会扣费。")
        tools,l=box(gap=8)
        self.all_btn=btn("全选素材","checklist",lambda:self.choose('全部'),"soft","全选可处理素材，保留需核对项")
        l.addWidget(self.all_btn)
        l.addWidget(btn("只选待超分",None,lambda:self.choose('待超分')))
        l.addWidget(btn("只选已有高清",None,lambda:self.choose('可回套'),"quiet"))
        l.addWidget(btn("全不选",None,lambda:self.choose(None),"quiet"))
        l.addStretch();self.l.addWidget(tools)
        self.table=ui.table(["","素材","剪映工程","核对依据","状态"],[38,0,205,116,106])
        self.l.addWidget(self.table,1);table_rows(items,self.table,check=True)
        if auto is False:
            for i,x in enumerate(items):
                if x.status=='可回套':self.table.item(i,0).setCheckState(Qt.Unchecked)
        self.reason=label("",AMBER,12);self.reason.setWordWrap(True);self.l.addWidget(self.reason)
        def detail(i,*_):
            x=items[i] if i>=0 else None
            self.reason.setText((x.detail or (str(x.target) if x.target else "")) if x else "")
            self.reason.setTextInteractionFlags(Qt.TextSelectableByMouse)
            self.reason.setVisible(bool(self.reason.text()))
        self.table.currentCellChanged.connect(detail)
        if items:self.table.setCurrentCell(0,1)
        self.note=label('',BLUE,12);self.l.addWidget(self.note)
        self.footer("检查费用与位置")
        self.table.itemChanged.connect(self.tally);self.tally()
    def choose(self,status):
        self.table.blockSignals(True)
        try:
            for i,x in enumerate(self.items):
                if not x.eligible():continue
                state=status=='全部' or x.status==status
                self.table.item(i,0).setCheckState(Qt.Checked if state else Qt.Unchecked)
        finally:self.table.blockSignals(False)
        self.tally()
    def tally(self,*_):
        self.picked=[x for i,x in enumerate(self.items) if self.table.item(i,0).checkState()==Qt.Checked]
        self.ok.setEnabled(bool(self.picked))
        targets=sum(len(target_paths(x)) for x in self.picked)
        self.note.setText(f"已选 {len(self.picked)} 条，待超分 {sum(bool(x.clip) for x in self.picked)} 条，对应 {targets} 份文件。下一步核对费用与位置，尚未提交。")

class Bill(Dialog):
    def __init__(self,parent,items,account,p,cloud_limit=None):
        super().__init__(parent,"确认处理范围",910)
        self.resize(910,min(680,QApplication.primaryScreen().availableGeometry().height()-70))
        self.book=None;self.initial=items
        self.items=items;self.priority=p;self.available=[x for x in items if x.eligible()]
        self.charge=sum(x.price(p) for x in self.available)
        excluded=len(items)-len(self.available)
        self.l.addWidget(label(f"共 {len(self.available)} 条    ·    预估 {self.charge} 积分"+
                              (f"    ·    {excluded} 条需核对，本次跳过" if excluded else ""),WHITE,20,True))
        if account:
            self.sub(ui.account_text(account)+"    "+ui.balance(account)+"    ·    "+c.mode(p).label+f"    ·    {c.mode(p).rate} 积分 / 秒")
        tbl=ui.table(["素材","剪映工程 / 来源","核对依据","处理方式","预估积分"],[0,194,116,116,74],0)
        table_rows(items,tbl,p)
        self.l.addWidget(tbl,1)
        self.path=QPlainTextEdit()
        self.path.setReadOnly(True);self.path.setFixedHeight(80);self.path.hide()
        self.table=tbl
        bar,h=box(gap=7);self.l.addWidget(bar)
        h.addWidget(label("文件位置",WHITE,14,True));h.addStretch()
        self.edit=btn('修改本条…','folder',self.edit_one,'soft')
        self.group_target=btn('批量改替换目录…',None,lambda:self.edit_one('target'),'quiet')
        self.group_out=btn('批量改结果目录…',None,lambda:self.edit_one('output'),'quiet')
        self.reset_paths=btn('还原本批',None,lambda:self.set_items(self.initial),'quiet')
        self.reset_paths.setEnabled(False)
        for b in (self.edit,self.group_target,self.group_out,self.reset_paths):h.addWidget(b)
        tbl.cellDoubleClicked.connect(lambda *_:self.edit_one())
        self.path.setStyleSheet("QPlainTextEdit{background:#f0f5f4;color:#41595c;border:0;border-radius:7px;padding:4px;font-size:12px;}")
        self.l.addWidget(self.path)
        replace=any(x.replacement for x in self.available)
        count=sum(len(target_paths(x)) for x in self.available)
        self.auto=QCheckBox(f"自动备份并替换所列 {count} 份文件" if replace else "自动备份并回套到所列分集草稿")
        self.auto.setChecked(replace and not any(x.from_master for x in self.available))
        def paths(i,*_):
            if i<0:return
            x=self.items[i]
            self.edit.setEnabled(x.eligible() and bool(x.target or (x.clip and not x.hd)))
            lines=[]
            if x.detail:lines.append(x.detail)
            if x.target and x.eligible() and self.auto.isChecked():
                lines.extend("替换   "+str(p) for p in target_paths(x))
            else:lines.append("来源   "+str(x.clip.src if x.clip else x.target or x.name))
            if x.eligible():lines.append("结果   "+str(x.hd or (x.clip.dest if x.clip else '—')))
            self.path.setPlainText("\n".join(lines))
        tbl.currentCellChanged.connect(paths)
        if items:tbl.setCurrentCell(0,0)
        row,t=box(gap=10)
        self.cap=QSpinBox();self.cap.setRange(0,100000000);self.cap.setValue(self.charge);self.cap.setSuffix(" 积分")
        if count:t.addWidget(self.auto)
        t.addStretch()
        if self.charge:t.addWidget(label("预估费用上限",DIM,12));t.addWidget(self.cap)
        self.l.addWidget(row)
        self.sub("只有「待超分」会上传并计费，实际扣费以剧梦为准。" if self.charge else "本次不创建新的付费任务。")
        self.submission=Submission(preferred_limit(parent) if cloud_limit is None else cloud_limit)
        self.l.addWidget(self.submission)
        self.submission.setVisible(bool(self.charge))
        self.scope=label("",DIM,12)
        self.scope.setWordWrap(True)
        if count:self.l.addWidget(self.scope)
        self.footer("确认处理");self.ok.setAutoDefault(False)
        def toggle(*_):
            auto=self.auto.isChecked()
            paths(tbl.currentRow())
            count=sum(len(target_paths(x)) for x in self.available)
            replace=any(x.replacement for x in self.available)
            external=sum(len(target_paths(x)) for x in self.available if x.replacement and not x.replacement.kind.endswith("副本"))
            self.scope.setStyleSheet(f"font-size:12px;color:{AMBER if external and auto else DIM};")
            self.auto.setText(f"自动备份并替换所列 {count} 份文件")
            self.group_target.setVisible(bool(auto and count))
            self.group_out.setVisible(any(x.clip and not x.hd for x in self.available))
            self.path.setVisible(bool(auto and count or any(x.clip for x in self.available)))
            if not auto:self.scope.setText("只保存超分结果，保留原片。")
            elif external:self.scope.setText(f"含 {external} 份手动指定文件或外部原片。所有引用相同路径的工程都会使用超分版，请核对位置。")
            else:self.scope.setText("逐条校验后替换所列草稿副本。文件占用时等待，内容有变时停止该条。可从「备份记录」还原。")
            funds=account.get('balance')
            blocked=self.charge>0 and isinstance(funds,(float,int)) and funds<self.charge
            self.ok.setEnabled(not blocked and any(x.clip or auto for x in self.available) and self.cap.value()>=self.charge)
            self.ok.setText(("确认上传" if self.charge else "确认处理")+(("并替换" if replace else "并回套") if auto else ""))
            if blocked:self.ok.setText("可用积分不足")
            elif not auto and not any(x.clip for x in self.available):self.ok.setText("请先勾选回套" if self.available else "无可用项目")
        self.toggle_paths=toggle
        self.cap.valueChanged.connect(toggle);self.auto.toggled.connect(toggle);toggle()
    def edit_one(self,mode='one'):
        i=self.table.currentRow()
        if mode=='one' and (i<0 or not self.edit.isEnabled()):return
        dlg=path_review.Edit(self,i,mode)
        if dlg.exec() and dlg.proposed is not None:self.set_items(dlg.proposed)
        dlg.deleteLater()
    def set_items(self,items):
        i=self.table.currentRow()
        self.items=items;self.available=[x for x in items if x.eligible()]
        table_rows(items,self.table,self.priority)
        self.reset_paths.setEnabled(items is not self.initial)
        if i>=0:self.table.setCurrentCell(i,0)
        self.toggle_paths()

class Manager(QObject):
    def __init__(self,main,run,checkpoint=None,*,restored=None):
        super().__init__(main);self.m=main;self.run=run;self.api=run.book.api if run.book else None
        self.job=None;self.note='正在准备';self.done=False;self.expired=False
        self.timer=QTimer(self);self.timer.setInterval(20000);self.timer.timeout.connect(self.tick)
        self.project=main.folder if restored is None else (Path(restored['project']) if restored['project'] else None)
        self.exiting=False
        self.path=checkpoint or resume_queue.location()/(uuid.uuid4().hex+'.batch')
        self.save_issue=''
        self.tray=None;self.stop_requested=False
        self.pending_review=None
        if not self.persist():self.run.paused=True
        self.timer.start()
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray=QSystemTrayIcon(QApplication.windowIcon(),self)
            self.tray.activated.connect(lambda *_:self.restore())
            menu=QMenu(main);menu.addAction("显示映序",self.restore);menu.addAction("查看任务",main.open_queue)
            menu.addAction("保存进度并退出",self.save_exit)
            self.tray.setContextMenu(menu);self.tray.show()
        self.m.dirty=False;self.m.activitybar.show();self.m.actionbtn.setText("查看队列")
        if self.save_issue:self.progress("队列已暂停，请检查磁盘空间。")
        elif restored is not None:self.progress("已恢复上次进度，继续跟踪原回执。")
        QTimer.singleShot(1,self.tick)
    def persist(self,*,restart=False):
        try:
            resume_queue.checkpoint(self.run,self.path,self.project,self.stop_requested,restart=restart)
            self.save_issue=''
            return True
        except Exception:
            self.save_issue='本地队列未能保存，请勿退出。'
            return False
    def save_exit(self):
        if self.exiting or self.stop_requested:return
        if self.m.busy or self.m.preparing or self.m.render_wait:
            return warn(self.m,'暂时无法退出','请等待当前本地操作结束后再保存进度。')
        if self.done:return self.m.close()
        self.exiting=True
        self.run.paused=True
        self.timer.stop()
        self.m.setEnabled(False)
        self.progress('正在保存进度，等待当前操作结束后自动退出。')
        if self.job is None:self.exit_when_saved()
    def exit_when_saved(self):
        # Worker has finished updating the job ledger, download and backup files.
        if not self.persist(restart=True):
            self.exiting=False;self.timer.start();self.m.setEnabled(True);self.restore()
            self.progress('已暂停，请检查磁盘空间后重新保存。')
            return warn(self.m,'进度未保存','映序仍在运行，队列已暂停。请检查磁盘空间和目录权限，再点「保存进度并退出」。')
        self.done=True
        if self.api:self.api.close()
        if self.tray:self.tray.hide()
        self.progress('进度已保存。正在退出…')
        QTimer.singleShot(0,self.finish_exit)
    def finish_exit(self):
        # A window already hidden in the system tray doesn't emit lastWindowClosed.
        if self.m.close() and not os.environ.get('JY_UI_TEST'):QApplication.quit()
    def close_choice(self):
        if self.exiting or self.stop_requested:return
        d=Dialog(self.m,'退出映序',490);d.setMinimumHeight(178)
        d.l.addWidget(label('还有任务在运行' if not self.run.paused else '队列已暂停',WHITE,18,True))
        d.sub('映序会等当前操作结束再退出。剧梦已接收的任务会继续处理。下次启动时，映序会自动提交剩余任务，并按原设置下载和替换。')
        back=btn('后台运行',None,lambda:d.done(2),'quiet')
        d.footer('保存进度并退出',back)
        result=d.exec();d.deleteLater()
        if result==1:self.save_exit()
        elif result==2:
            if self.tray:self.m.hide();self.tray.showMessage('映序','正在后台运行，可通过托盘图标返回。',QSystemTrayIcon.Information,3500)
            else:self.m.showMinimized()
    def restore(self):
        self.m.showNormal();self.m.raise_();self.m.activateWindow()
    def progress(self,text):
        if self.exiting and not self.done:text='保存进度并退出  ·  等待当前操作结束'
        if self.save_issue:text=self.save_issue+'  '+text
        self.note=text;total=len(self.run.items);n=total-len(self.run.pending())
        short=f'任务 {n}/{total}     '+text
        elide(self.m.activity,short,max(360,self.m.width()-210));self.m.tasks.setText('任务中心  '+str(len(self.run.pending())) if not self.done else '任务中心')
        if hasattr(self.m,"update_state"):self.m.update_state()
        if self.tray:self.tray.setToolTip(short[:100])
    def tick(self):
        if self.done or self.job or self.exiting or self.run.paused or (self.m.busy and not self.run.hold_writes):return
        self.job=ui.Worker(self,self.run.pump)
        self.job.status.connect(self.progress);self.job.finished.connect(self.finished);self.job.start()
    def finished(self):
        err=self.job.error;self.job.deleteLater();self.job=None
        if self.exiting:return self.exit_when_saved()
        if self.project and self.project==self.m.folder:
            by_key={r.uid:r for r in getattr(self.m,'rows',[])}
            for x in self.run.items:
                row=by_key.get((x.ep,x.name))
                if row and result_index.merge(row,x):
                    self.m.update_result_label(row)
                    for peer in by_key.values():
                        if peer is not row and peer.a==row.a and result_index.merge(peer,x):self.m.update_result_label(peer)
        if not self.persist() and not self.stop_requested:
            self.run.paused=True;self.progress('已暂停，检查磁盘后再继续。');return
        if self.stop_requested:
            for x in self.run.pending():x.status='停止跟踪';x.auto=False
        elif err:
            self.run.paused=True;self.expired=isinstance(err,c.Verify)
            self.progress(message(err)+"   ·   队列已暂停");return
        counts=Counter(shown_status(x) for x in self.run.items)
        self.done=not self.run.pending()
        if self.done:
            self.timer.stop()
            if self.api:self.api.close()
            if self.m.folder or self.m.manual:self.m.reload()
        msg=("已结束     " if self.done else ("已暂停     " if self.run.paused else ""))+"    ".join(k+" "+str(n) for k,n in counts.items())
        if not self.done and not self.run.paused and counts['本地待提交']:
            if self.run.wait_reason:msg+='    ·    '+self.run.wait_reason+'，稍后自动检查'
            elif not self.run.room():msg+=f'    ·    已达自定义上限 {self.run.cloud_limit} 条，空出名额后自动补交'
            elif self.run.can_feed():QTimer.singleShot(100,self.tick)
        self.progress(msg)
        if self.done and self.pending_review and not self.stop_requested:
            action,self.pending_review=self.pending_review,None
            QTimer.singleShot(0,action)
        elif not self.done and not self.run.paused and self.run.quick_poll and not self.run.wait_reason:
            QTimer.singleShot(0,self.tick)
        if self.done and self.tray:
            self.tray.showMessage("映序",msg,QSystemTrayIcon.Information,5000)
            if self.m.isVisible():self.tray.hide()
    def pause(self):
        if self.exiting or self.done or self.stop_requested:return
        if self.save_issue and not self.persist():return self.progress('请检查磁盘后重试。')
        if self.expired:
            gate=ui.Gate(self.m,True)
            if not gate.exec():return
            if gate.api.ids!=self.api.ids:
                gate.api.close();warn(self.m,"账号不一致","请使用提交任务时的账号与团队。");return
            self.api.close();self.api=self.run.book.api=gate.api;self.expired=False
        self.run.paused=not self.run.paused
        self.progress('已暂停，当前网络操作结束后生效' if self.run.paused else '正在继续')
        self.tick()
    def stop(self):
        if self.exiting or self.done:return
        self.run.paused=True;self.stop_requested=True;self.persist()
        if not self.job:
            for x in self.run.pending():x.status="停止跟踪";x.auto=False
            self.done=True;self.timer.stop()
            if self.api:self.api.close()
            self.progress("已停止排队与自动回套。已提交项仍可到任务记录查询。")
    def change_limit(self,value):
        if self.done or self.stop_requested or self.exiting:return
        self.run.set_limit(value)
        remember_limit(self.m,value)
        if not self.job:self.persist()
        self.progress(('已切换为自动提交' if not value else f'本批云端上限已改为 {value} 条')+
                      ('   ·   队列已暂停' if self.run.paused else ''))
        if not self.job and not self.run.paused and not self.run.wait_reason:QTimer.singleShot(0,self.tick)
    def show(self):
        d=Dialog(self.m,"任务队列",828);d.resize(828,578)
        d.l.addWidget(label("任务队列",WHITE,19,True))
        if any(x.clip for x in self.run.items):d.sub(c.mode(self.run.priority).label+f"    ·    {c.mode(self.run.priority).rate} 积分 / 秒")
        control=Submission(self.run.cloud_limit,self.change_limit)
        d.l.addWidget(control)
        control.setVisible(any(x.clip for x in self.run.items))
        n=label('',BLUE,12);d.l.addWidget(n)
        t=ui.table(['素材','剪映工程 / 来源','核对依据','状态'],[0,185,116,126],0);d.l.addWidget(t,1)
        d.sub("保存退出后，下次打开会自动继续。已提交任务只查原回执。「停止队列」会取消自动恢复。")
        row,l=box(gap=8);pause=btn("暂停",None,self.pause)
        stop=btn("停止队列",None,self.stop,'quiet')
        l.addWidget(pause);l.addWidget(stop);l.addStretch()
        def leave():
            d.accept()
            QTimer.singleShot(0,self.save_exit)
        save=btn("保存进度并退出",None,leave,'soft')
        l.addWidget(save)
        l.addWidget(btn("完成",None,d.accept,"primary"));d.l.addWidget(row)
        def draw():
            control.setEnabled(not self.done and not self.stop_requested and not self.exiting)
            save.setEnabled(control.isEnabled())
            table_rows(self.run.items,t)
            elide(n,self.note,760)
            pause.setText("重新验证" if self.expired else "继续" if self.run.paused else "暂停")
            pause.setEnabled(not self.done and not self.stop_requested)
            stop.setEnabled(not self.done and not self.stop_requested)
        timer=QTimer(d);timer.timeout.connect(draw);timer.start(1000);draw();d.exec();timer.stop();d.deleteLater()

def active(main):
    if getattr(main,"preparing",None):
        main.task_center();return True
    if main.render_wait:
        main.screen_draft();return True
    if main.queue and not main.queue.done:
        main.queue.show();return True
    return False

def launch(main,run,checkpoint=None,*,restored=None):
    if main.queue:
        if main.queue.tray:main.queue.tray.hide()
        main.queue.deleteLater()
    main.queue=Manager(main,run,checkpoint,restored=restored)

def review(main,items,book,p,account,checkpoint=None,*,auto=None,cloud_limit=None):
    d=Bill(main,items,account,p,cloud_limit)
    d.book=book
    if auto is not None:
        d.auto.setChecked(bool(auto and any(target_paths(x) for x in d.available)))
        if d.auto.isChecked():d.path.show()
    if checkpoint:
        d.auto.setChecked(False)
        d.setWindowTitle("恢复队列 · 已提交的任务只查询原回执")
    if d.exec():
        limit=d.submission.value()
        run=flow.Run(d.items,book,p,d.cap.value(),d.auto.isChecked(),cloud_limit=limit)
        if d.charge:remember_limit(main,limit)
        launch(main,run,checkpoint);return True
    return False

def smart(main,episodes=None,*,auto=None,only_pending=False):
    import timeline_catalog as tc
    if active(main):return
    main.refresh_draft_names()
    if not main.folder:return warn(main,'请先选择分集项目','可以从剪映整理分集项目。手动目录请用视频超分或回套预检。')
    if episodes is not None and auto is not None:
        return scan_selected(main,set(episodes),bench.get_mode(main),auto=auto,only_pending=only_pending)
    d=Dialog(main,"智能超分",560)
    d.l.addWidget(label("选择需要处理的集数",WHITE,18,True))
    picked=set(episodes) if episodes is not None else {r.ep for r in bench.chosen_rows(main) if r.ep}
    d.sub("将扫描所选集数的全部素材，下一步逐条确认。" if picked else "扫描所选集数的全部素材。只读取本地文件，下一步逐条确认。")
    checks={};scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setFrameShape(QFrame.NoFrame)
    inner,lay=box('v',m=(10,6,12,6),gap=10)
    for e in dict.fromkeys(r.ep for r in main.rows if r.ep):
        a=QCheckBox(tc.display(main,e)+'      '+main.draft_views[e].label);a.setChecked(e in picked if picked else main.ep in (None,e))
        checks[e]=a;lay.addWidget(a)
    lay.addStretch();scroll.setWidget(inner);scroll.setMinimumHeight(240);d.l.addWidget(scroll)
    options=ui.Options(compact=True);bench.set_options(options,main);d.l.addWidget(options)
    allbtn=btn("全选",None,lambda:[a.setChecked(True) for a in checks.values()],'quiet')
    d.footer('扫描所选集数',allbtn)
    def update():
        count=sum(b.isChecked() for b in checks.values())
        d.ok.setEnabled(bool(count));d.ok.setText(f'扫描 {count} 集' if count else '选择集数')
    for b in checks.values():b.toggled.connect(update)
    update()
    if not d.exec():return
    eps={e for e,a in checks.items() if a.isChecked()};p=options.code()
    scan_selected(main,eps,p)

def scan_selected(main,eps,p,*,auto=None,only_pending=False,local_selection=None):
    if not eps:return
    if not eps.issubset({r.ep for r in main.rows if r.ep}):
        return warn(main,"请重新选集","集数已变化或无法识别。请刷新后重新勾选。")
    if any(r.state=='查找原片' and r.ep in eps for r in main.rows):return warn(main,'正在查找原片','请等所选集数的原片核对完毕再开始处理。')
    rows=[r for r in main.rows if r.ep in eps and (local_selection is None or r.uid in local_selection and r.b)]
    wanted={(r.ep,r.name) for r in rows if r.state==bench.MISSING and bench.actionable(r)}
    if only_pending and not wanted:
        return warn(main,'没有待超分原片','所选集数的素材状态已变化，请刷新后重试。')
    def found(items,after_launch=None):
        if not items:
            return warn(main,'未发现可处理的原片','所选时间线没有已确认的可见视频。未上传、未扣费。')
        if local_selection is not None:
            items=[x for x in items if not x.clip and (x.ep,x.name) in local_selection]
        if only_pending:
            items=[x for x in items if (x.ep,x.name) in wanted and x.status not in ('可回套','已回套','待整理')]
        picker=Select(main,items,auto)
        if not picker.exec():return
        selection=picker.picked
        book=None;account={}
        if any(x.clip for x in selection):
            gate=ui.Gate(main)
            if not gate.exec():return
            book=Jobs(gate.api);account=gate.account
        def end(_):
            if review(main,selection,book,p,account,auto=auto):
                if after_launch:after_launch(main.queue)
            elif book:book.api.close()
        main.job("检查重复素材与历史记录",lambda:flow.plan(selection,book,p,print),end)
    probe_rows=[r for r in rows if not only_pending or (r.ep,r.name) in wanted or r.obj.get('_pool')]
    project,views=main.folder,main.draft_views
    def inventory(failures,scope=None):
        selected=eps if scope is None else scope
        current,contexts=rows,views
        if local_selection is None and any(r.obj.get('_evidence')=='unavailable' for r in rows):
            import studio,timeline_catalog as tc
            from material_rows import project_rows
            fresh=tc.project(studio.load_project(project),receipts=True,history_root=project)
            updated,contexts=project_rows(project,fresh)
            current=[r for r in updated if r.ep in eps]
            if only_pending:
                wanted.update(r.uid for r in current if r.obj.get('_proven') and r.state==bench.MISSING)
        result=flow.inventory(project,contexts,current,selected,print,p,save_only=auto is False)
        for e,reason in failures.items():
            if not any(x.ep==e for x in result):
                from timeline_catalog import display
                result.append(flow.Item(e,display(main,e),status='需核对',detail=reason))
        for x in result:
            if x.ep in failures and x.status=='需核对':x.detail=failures[x.ep]
        return result
    def early(pending,begin):
        def first(result):
            if not any(x.eligible() and x.clip for x in result):return begin()
            found(result,after_launch=begin)
        main.job('核对已确认的时间线',lambda:inventory({},eps-pending),first)
    checked_scan(main,probe_rows,views,inventory,found,early=early if local_selection is None else None,verify=auto is not False or
                 any(r.obj.get('_evidence') in ('backup','unavailable') for r in probe_rows))

def checked_scan(main,rows,views,inventory,found,*,verify=True,early=None):
    import actual_refs as refs,threading,draft_render as dr
    if verify and (getattr(main,'preparing',False) or getattr(main,'render_wait',None)):
        return warn(main,'预览正在运行','请等待预览任务结束，再核验剪映引用。')
    def prepare():
        batches=[]
        if verify:
            for ep in dict.fromkeys(r.ep for r in rows if r.ep):
                folder=flow.source_folder(views.get(ep),ep)
                if not folder:continue
                group=[r for r in rows if r.ep==ep and refs.needed(folder,r.obj)]
                if not group:continue
                try:todo=refs.needs_probe(folder,ep,group)
                except (OSError,ValueError):continue
                if todo:batches.append((folder,ep,group))
        return batches
    def start(batches):
        if not batches:return main.job("核对素材与剪映引用",lambda:inventory({}),found)
        d=Dialog(main,"核验剪映实际引用",560)
        d.l.addWidget(label(f"{len(batches)} 条时间线需要后台核验",WHITE,19,True))
        from timeline_catalog import display
        d.sub("、".join(display(main,ep) for _,ep,_ in batches)+" 的轨道路径无法直接读取。映序会逐条核验临时副本，补齐剪映实际读取的原片。")
        d.sub("请先保存并退出剪映。核验期间请保持剪映关闭。临时视频只在本机缓存，结束后清理临时工程。")
        d.sub("本地核验免费。提交前可核对素材、实际路径和费用，替换前会备份原片。")
        pending={e for _,e,_ in batches}
        mixed=bool(early and any(r.ep and r.ep not in pending and not r.obj.get('_pool') and
                                not r.b for r in rows))
        parallel=QCheckBox('优先提交已确认的集数，同时核验其余集数') if mixed else None
        if parallel:
            d.l.addWidget(parallel)
            d.sub('可先确认第一批费用。核验时只上传、下载已授权的素材，核验结束后再写回。新增素材在第一批完成后单独确认。')
        d.footer("开始核验")
        if parallel:parallel.toggled.connect(lambda v:d.ok.setText('核对第一批' if v else '开始核验'))
        if not d.exec():return
        stop=threading.Event()
        def run():
            failures={}
            for i,(folder,ep,group) in enumerate(batches,1):
                if stop.is_set():return
                def report(msg):print(f"{i}/{len(batches)} · "+display(main,ep)+" · "+msg)
                while dr.jy_running():
                    report("等待剪映退出，保存并退出后自动继续")
                    if stop.wait(2):return
                try:
                    count=refs.probe(folder,ep,group,report,stop,project=local_project)
                    if not count and refs.proven_scope(folder,ep,[r.obj for r in group])!=set():
                        failures[ep]='剪映未确认此时间线使用的原片，请检查是否为空或缺失。'
                except (ValueError,OSError) as exc:
                    failures[ep]=str(exc)
                    if dr.jy_running():break
            if not stop.is_set():return failures if concurrent else inventory(failures)
        concurrent=False
        def begin(manager=None):
            nonlocal concurrent
            def finish(items):
                if items is None or stop.is_set():return
                if not manager:return found(items)
                failures=items
                def second():
                    if main.folder!=local_project or main.queue is not manager or manager.stop_requested or manager.exiting:return
                    if main.busy or main.preparing or main.render_wait:return
                    main.job('核对其余时间线',lambda:inventory(failures,pending),found)
                if manager.done:QTimer.singleShot(0,second)
                else:
                    manager.pending_review=second
                    manager.progress('核验结束，首批完成后将核对剩余素材。')
            if manager:
                manager.run.hold_writes=True
                concurrent=True
            def resume_writes(*_):
                manager.run.hold_writes=False
                QTimer.singleShot(0,manager.tick)
            main.job('后台超分中 · 核验其余时间线' if manager else '核验剪映实际引用',run,finish)
            if manager:main.busy.finished.connect(resume_writes)
            cancel=btn('停止核验，保留已提交任务' if manager else '停止核验',None,lambda:stop.set(),'quiet')
            cancel.clicked.connect(lambda:cancel.setText('正在停止并清理临时工程…'))
            cancel.clicked.connect(lambda:cancel.setEnabled(False))
            main.busy.l.addWidget(cancel)
        overlap=bool(parallel and parallel.isChecked())
        if overlap:return early(pending,begin)
        begin()
    local_project=getattr(main,'folder',None)
    main.job("读取分集时间线",prepare,start)
