from PySide6.QtCore import Qt,QRectF,QSize,QPointF
from PySide6.QtWidgets import *
from PySide6.QtGui import *
from PySide6.QtSvg import QSvgRenderer
from pathlib import Path
from functools import lru_cache

BRAND="映序"
ACCENT="#18776F"
AMBER="#955B15"
BLUE="#216C88"
WHITE="#243E42"
DIM="#62757C"
SEA="#167460"
DANGER="#B0443C"
DROP="background:#F1F7F7;border:1px solid #D5E2E0;"
PATHS={
 "prev":"M15 6L9 12L15 18",
 "home":"M3 11L12 3L21 11V21H15V14H9V21H3Z",
 "split":"M12 3V21 M8 12H2L5 9M2 12L5 15M16 12H22L19 9M22 12L19 15",
 "panes":"M3 5H21V19H3Z M12 5V19",
 "loupe":"M17 10A7 7 0 1 1 3 10A7 7 0 1 1 17 10M15 15L21 21M7 10H13M10 7V13",
 "columns":"M3 5H21V19H3Z M12 2V22 M6 12H9 M15 12H18",
 "wave":"M3 9V15 M7 5V19 M12 2V22 M17 6V18 M21 9V15",
 "cloud":"M5 18A4 4 0 0 1 5 10A7 7 0 0 1 19 10A4 4 0 0 1 19 18 M12 21V11 M8 15L12 11L16 15",
 "queue":"M2 5H20 M2 11H12 M2 17H10 M22 16A5 5 0 1 1 12 16A5 5 0 1 1 22 16 M17 13V16L19 17",
 "more":"M5 12h0.5 M12 12h0.5 M19 12h0.5",
 "folder":"M3 6Q3 4 5 4H10L12 7H19Q21 7 21 9V18Q21 20 19 20H5Q3 20 3 18Z M3 10H21",
 "open":"M3 17V6Q3 4 5 4H10L12 7H19Q21 7 21 9 M3 19L6 11H22L19 19H3Z",
 "import":"M3 15V19H21V15 M12 3V15 M7 10L12 15L17 10",
 "plus":"M12 5V19 M5 12H19",
 "refresh":"M20 5V10H15 M19.7 10A8 8 0 1 0 19 16",
 "back":"M3 5V10H8 M3.6 10A8.5 8.5 0 1 1 5 18 M12 7V12L15.5 14",
 "help":"M21 12A9 9 0 1 1 3 12A9 9 0 1 1 21 12 M9.4 9A2.65 2.65 0 1 1 14.5 10Q14 11 13 11.6Q12 12 12 13.6 M12 16.5V16.7",
 "camera":"M3 6H21V18H3Z M7 10L11 14L14 11L18 15 M16 9H16.2",
 "film":"M3 5H21V19H3Z M7 5V19 M17 5V19 M3 10H7 M3 14H7 M17 10H21 M17 14H21",
 "down":"M6 9L12 15L18 9",
 "next":"M9 6L15 12L9 18",
 "pair":"M3 8H20L16 4 M21 16H4L8 20",
 "link":"M10 7L11 6L13 4A5 5 0 1 1 20 11L17 14 M14 17L11 20A5 5 0 0 1 4 13L7 10 M8 16L16 8",
 "search":"M17 10A7 7 0 1 1 3 10A7 7 0 1 1 17 10 M15.5 15.4L21 21",
 "grid":"M3 3H10V10H3Z M14 3H21V10H14Z M3 14H10V21H3Z M14 14H21V21H14Z",
 "copy":"M8 8H20V21H8Z M4 15V3H15", "check":"M5 12L10 17L20 6",
 "backup":"M4 8H20V20H4Z M3 4H21V8H3Z M10 12H14",
 "list":"M4 6H6 M4 12H6 M4 18H6 M10 6H20 M10 12H20 M10 18H20",
 "play":"M7 4L20 12L7 20Z",
 "expand":"M4 10V4H10 M14 4H20V10 M20 14V20H14 M10 20H4V14",
 "filter":"M3 6H21 M6 12H18 M10 18H14",
 "checklist":"M3 6L5 8L8 4 M11 6H21 M3 13L5 15L8 11 M11 13H21 M11 19H21",
 "pause":"M8 5V19 M16 5V19",
 "stepback":"M5 5v14 M19 5L8 12L19 19Z",
 "step":"M19 5v14 M5 5L16 12L5 19Z",
 "volume":"M3 10H7L12 5V19L7 14H3Z M15 9Q18 12 15 15 M18 6Q24 12 18 18",
 "clear":"M6 6L18 18 M18 6L6 18",
}
@lru_cache(None)
def icon(k,c="#516970",sz=18):
    svg=f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="{PATHS[k]}" stroke="{c}" stroke-width="1.75" stroke-linecap="round" fill="none" stroke-linejoin="round"/></svg>'
    px=QPixmap(sz*2,sz*2);px.fill(Qt.transparent)
    p=QPainter(px);QSvgRenderer(svg.encode()).render(p);p.end();px.setDevicePixelRatio(2)
    return QIcon(px)
def logo(size):
    svg="""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
    <defs>
    <linearGradient id="enamel" x1="0" x2="0.9" y1="0" y2="1"><stop stop-color="#91D7CA"/><stop offset=".48" stop-color="#249386"/><stop offset="1" stop-color="#105059"/></linearGradient>
    <linearGradient id="glass" x1=".05" x2=".93" y1=".05" y2=".9"><stop stop-color="#FFFFFF"/><stop offset="1" stop-color="#E0F5EA"/></linearGradient>
    </defs>
    <rect x="3" y="3" width="122" height="122" rx="30" fill="url(#enamel)"/>
    <rect x="4" y="4" width="120" height="120" rx="29" fill="none" stroke="#E0FAEE" stroke-opacity=".45" stroke-width="2"/>
    <path d="M26 54L32 38Q34 31 43 31H96Q103 31 101 38L96 54Z" fill="#0D5E60" opacity=".35"/>
    <path d="M27 47L32 35Q35 28 43 28H96Q103 28 101 36L99 41H41Q32 41 27 47" fill="#EBFDF1" opacity=".79"/>
    <path fill="url(#glass)" fill-rule="evenodd" d="M27 58Q29 49 39 49H103Q110 49 107 58L97 91Q95 100 85 100H22Q15 100 18 91Z M55 61Q53 60 53 64V85Q53 89 56 87L76 76Q79 74 76 72Z"/>
    </svg>"""
    px=QPixmap(size,size);px.fill(Qt.transparent)
    p=QPainter(px);QSvgRenderer(svg.encode()).render(p);p.end()
    return px
def light_frame(w):
    if __import__('os').name=='nt':
        try:
            import ctypes as C
            C.windll.dwmapi.DwmSetWindowAttribute(C.c_void_p(int(w.winId())),20,C.byref(C.c_int(0)),4)
        except Exception:pass
def label(t='',color=WHITE,size=13,bold=False):
    o=QLabel(t);o.setStyleSheet(f"color:{color};font-size:{size}px;font-weight:{600 if bold else 400};background:transparent;border:none;")
    return o
def btn(text,ic=None,fn=None,kind='',tip=None):
    b=QPushButton(text);b.setObjectName(kind);b.setAutoDefault(False)
    if ic:
        b.setIcon(icon(ic,"#ffffff" if kind=='primary' else '#536C71'))
        b.setIconSize(QSize(17,17))
    if tip:b.setToolTip(tip)
    if fn:b.clicked.connect(lambda checked=False:fn())
    b.setCursor(Qt.PointingHandCursor)
    return b
def box(direction='h',m=(0,0,0,0),gap=0,bg=None):
    w=QFrame()
    if bg:
        w.setObjectName("pane")
        w.setStyleSheet(f'QFrame#pane{{background:{bg};}}')
    ly=(QHBoxLayout if direction=='h' else QVBoxLayout)(w)
    ly.setContentsMargins(*m);ly.setSpacing(gap)
    return w,ly
def line(vertical=False):
    f=QFrame()
    f.setStyleSheet('background:#e4ebe9')
    if vertical:f.setFixedWidth(1)
    else:f.setFixedHeight(1)
    return f
def brush(txt,c):
    q=QTableWidgetItem(str(txt));q.setForeground(QColor(c));return q
def elide(w,text,maxw):
    w.setText(w.fontMetrics().elidedText(text,Qt.ElideMiddle,maxw))
    w.setToolTip(text)
def showfile(p):
    if p is None:return
    if not p.exists():
        return warn(None,'路径不存在',str(p))
    if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(p))):
        warn(None,'无法打开',str(p))
def warn(w,h,txt):
    msg=QMessageBox(w);msg.setWindowTitle(h);msg.setTextFormat(Qt.PlainText)
    msg.setText(txt);msg.setMinimumWidth(380)
    msg.addButton('知道了',QMessageBox.AcceptRole);light_frame(msg);msg.exec()

dark=light_frame  # older panels call this before showing a native window
QSS="""
QMainWindow,QDialog,QMessageBox{background:#FCFDFD;color:#243E42;}
QWidget{color:#263E45;font-size:13px;font-family:'Microsoft YaHei UI';outline:none;}
QLabel{background:transparent;}
QToolTip{background:white;color:#28434B;padding:6px;border:1px solid #CADAD8;}
QPushButton{background:white;border:1px solid #D9E4E3;border-radius:10px;min-height:32px;padding:0 12px;}
QPushButton:hover{background:#F0F6F6;border-color:#BDD8D3;}
QPushButton:pressed{background:#E5F1EE;}
QPushButton:disabled{background:#F3F6F5;color:#869693;border-color:#EBF0EF;}
QPushButton#quiet{background:transparent;border:1px solid transparent;padding:0 10px;}
QPushButton#quiet:hover,QPushButton#quiet:checked{background:#E9F1F0;}
QPushButton#quiet:disabled,QPushButton#small:disabled{color:#97A9AC;}
QPushButton#small{background:transparent;border:none;padding:0 5px;min-height:27px;}
QPushButton#small:hover{background:#e3eeed;}
QPushButton#soft,QPushButton#primary{color:#fff;background:#20786F;border:none;font-weight:600;padding:0 18px;min-height:36px;border-radius:17px;}
QPushButton#soft{color:#226C65;background:#EAF4F1;font-weight:500;}
QPushButton#soft:hover{background:#D8EDE8;}
QPushButton#primary:hover{background:#1A877B;}
QPushButton#primary:pressed{background:#125F59;}
QPushButton#primary:disabled,QPushButton#soft:disabled{background:#E9F0EF;color:#7B908F;}
QPushButton#tab{font-size:13px;padding:0 11px;color:#536A72;background:transparent;border:none;min-height:30px;}
QPushButton#tab:checked{color:#126758;background:#E3F1ED;font-weight:600;}
QPushButton#tab:disabled{color:#829592;}
QLineEdit,QComboBox,QPlainTextEdit,QSpinBox{background:#F4F7F8;border:1px solid #D9E3E4;border-radius:9px;min-height:30px;padding:0 10px;selection-background-color:#277A79;selection-color:white;}
QLineEdit:focus,QComboBox:focus,QPlainTextEdit:focus{background:white;border-color:#589993;}
QComboBox{padding:0 10px;}
QComboBox::drop-down{border:none;width:22px;}
QComboBox QAbstractItemView,QMenu{color:#2E474E;background:#fff;border:1px solid #DCE5E5;outline:none;selection-color:#155D56;selection-background-color:#E4F0ED;padding:5px;}
QMenu::item{padding:8px 23px;border-radius:6px;}QMenu::item:selected{background:#E9F4F2;}QMenu::item:disabled{color:#94A5A9;}
QMenu::separator{height:1px;background:#E1EAE9;margin:5px 2px;}
QListWidget,QTableWidget,QTableView,QTreeWidget{background:white;border:none;gridline-color:#E8EDEC;alternate-background-color:#F7F9F9;selection-background-color:#E6F1EF;selection-color:#174D48;outline:0;}
QScrollArea,QScrollArea>QWidget>QWidget{background:transparent;}
QTableView::item{padding:0 6px;border:0;border-bottom:1px solid #E9EEEE;}
QTableView::item:hover{background:#F3F8F7;}
QTableView::item:selected{background:#E5F2F0;color:#145952;}
QTableView::indicator,QCheckBox::indicator,QListView::indicator{width:15px;height:15px;border:1px solid #9CB2B5;border-radius:5px;background:white;}
QHeaderView::section{background:#F1F5F5;color:#52656D;border:none;padding:0 8px;border-bottom:1px solid #E3ECEA;font-size:12px;}
QListWidget::item{min-height:32px;padding:2px 6px;border-radius:8px;}
QListWidget::item:selected{background:#E6F2EF;}
QListWidget#episodes,QListWidget#episodes::item,QListWidget#episodes::item:selected,QListWidget#episodes::item:hover{background:transparent;padding:0;border:0;}
QPushButton#seg{font-size:13px;color:#566E74;border:0;background:transparent;min-height:28px;padding:0 12px;border-radius:14px;}
QPushButton#seg:checked{color:#1F474A;background:white;font-weight:600;}
QPushButton#seg:hover:!checked{background:#E1EBEB;}
QPushButton#seg:disabled{color:#92A4AA;}
QSpinBox{padding:4px 12px;}
QCheckBox,QRadioButton{spacing:8px;}
QRadioButton::indicator{width:13px;height:13px;background:white;border:1px solid #92AAAC;border-radius:7px;}
QRadioButton::indicator:checked{border:4px solid #21766B;background:white;width:7px;height:7px;border-radius:8px;}
QScrollBar:vertical{border:none;background:transparent;width:9px;}
QScrollBar:horizontal{border:none;background:transparent;height:9px;}
QScrollBar::handle{background:#C4D2D1;border-radius:4px;min-height:26px;min-width:26px;}
QScrollBar::handle:hover{background:#95B1AE;}
QScrollBar::add-line,QScrollBar::sub-line{height:0;width:0;}
QScrollBar::add-page,QScrollBar::sub-page{background:none;}
QSlider::groove:horizontal{height:4px;background:#D9E4E6;border-radius:2px;}
QSlider::sub-page:horizontal{background:#268578;border-radius:2px;}
QSlider::handle:horizontal{width:12px;background:#218277;margin:-4px 0px;border-radius:6px;}
QProgressBar{border:none;background:#E4EDEC;max-height:4px;min-height:4px;}
QProgressBar::chunk{background:#268477;}
"""
from PySide6.QtCore import QUrl
def setup(app):
    app.setStyle('Fusion')
    font=QFont('Microsoft YaHei UI',10)
    font.setStyleStrategy(QFont.PreferAntialias)
    font.setHintingPreference(QFont.PreferNoHinting)
    app.setFont(font)
    app.setApplicationDisplayName(BRAND)
    app.setWindowIcon(QIcon(logo(256)))
    pal=app.palette()
    for role,cs in [(QPalette.Window,'#FAFCFC'),(QPalette.Base,'#fff'),(QPalette.Text,WHITE),(QPalette.Button,'#F1F6F5'),(QPalette.ButtonText,WHITE),(QPalette.Highlight,'#267C76'),(QPalette.HighlightedText,'#FFFFFF'),(QPalette.PlaceholderText,'#70868B'),(QPalette.WindowText,WHITE)]:
        pal.setColor(role,QColor(cs))
    app.setPalette(pal)
    app.setStyleSheet(QSS+"""
QListView::indicator:checked,QTableView::indicator:checked,QCheckBox::indicator:checked{background:#20786F;border-color:#20786F;image:url(:/unused);}
""".replace('image:url(:/unused);','image:url("'+str(Path(__file__).parent/'check.svg').replace('\\','/')+'");'))
