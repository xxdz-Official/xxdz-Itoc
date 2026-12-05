// ============================================================================
// CzePlayer - runCZE.py的C++版本！运行xxdz_Itoc CzeData文件的弹窗解释播放器
// ============================================================================
#include <QApplication>
#include <QWidget>
#include <QJsonDocument>
#include <QJsonObject>
#include <QJsonArray>
#include <QJsonValue>
#include <QFile>
#include <QDir>
#include <QFileInfo>
#include <QTimer>
#include <QThread>
#include <QProcess>
#include <QHash>
#include <QList>
#include <QPointer>
#include <QSet>
#include <QScreen>
#include <QSysInfo>
#include <QSystemTrayIcon>
#include <QMenu>
#include <QAction>
#include <QIcon>
#include <QStyle>
#include <QDesktopServices>
#include <QUrl>
#include <QPainter>
#include <QPainterPath>
#include <QPropertyAnimation>
#include <QParallelAnimationGroup>
#include <QSequentialAnimationGroup>
#include <QAbstractAnimation>
#include <QEasingCurve>
#include <QMouseEvent>
#include <QShowEvent>
#include <QCloseEvent>
#include <QBoxLayout>
#include <QProgressBar>
#include <QLineEdit>
#include <QRadioButton>
#include <QCheckBox>
#include <QGroupBox>
#include <QTabWidget>
#include <QLabel>
#include <QPushButton>
#include <QFrame>
#include <QFontMetrics>
#include <QPixmap>
#include <QMovie>
#include <QRandomGenerator>
#include <QDateTime>
#include <QDebug>
#include <QRegularExpression>
#include <QMetaObject>
#include <QStyleFactory>
#include <QElapsedTimer>
#include <QRadialGradient>
#include <QShortcut>
#include <QXmlStreamReader>
#include <QtMath>
#include <memory>
#include <functional>
#include <optional>

#include <windows.h>
#include <dwmapi.h>
#include <mmsystem.h>

// ============================================================================
// 工具函数
// ============================================================================
namespace cz {

inline int screenW(){ auto*s=QApplication::primaryScreen(); return s?s->size().width():1920; }
inline int screenH(){ auto*s=QApplication::primaryScreen(); return s?s->size().height():1080; }
inline QRect screenGeom(){ auto*s=QApplication::primaryScreen();
    return s?s->availableGeometry():QRect(0,0,1920,1080); }

inline int    ji(const QJsonObject&o,const QString&k,int d=0){
    auto v=o.value(k); if(v.isDouble())return v.toInt(d);
    if(v.isString())return v.toString().toInt(); return d; }

// Qt6 的 QVariant::toInt 不再有 toInt(int defaultValue) 重载，只有 toInt(bool* ok)，
// 直接传数字会报 "invalid conversion from 'int' to 'bool*'"。
// 这里包一层，保留“默认值”语义。
inline int vInt(const QVariant&v,int d=0){
    bool ok=false;
    int r=v.toInt(&ok);
    return ok?r:d;
}
inline double vDouble(const QVariant&v,double d=0){
    bool ok=false;
    double r=v.toDouble(&ok);
    return ok?r:d;
}
inline QString vStr(const QVariant&v,const QString&d={}){
    if(!v.isValid())return d;
    return v.toString();
}
inline double jd(const QJsonObject&o,const QString&k,double d=0){
    auto v=o.value(k); if(v.isDouble())return v.toDouble(d);
    if(v.isString()){bool ok;double r=v.toString().toDouble(&ok);return ok?r:d;} return d; }
inline QString js(const QJsonObject&o,const QString&k,const QString&d={}){
    auto v=o.value(k); if(v.isString())return v.toString();
    if(v.isDouble())return QString::number(v.toDouble()); return d; }

inline double ease(double t,const QString&e){
    t=qBound(0.0,t,1.0);
    if(e=="ease_in"||e=="linear_in") return t*t;
    if(e=="ease_out")return 1-(1-t)*(1-t);
    if(e=="ease_in_out"||e=="linear_out"){ if(t<0.5)return 2*t*t; double u=-2*t+2; return 1-u*u/2; }
    return t;
}

inline void clickMouse(){
    mouse_event(MOUSEEVENTF_LEFTDOWN,0,0,0,0);
    mouse_event(MOUSEEVENTF_LEFTUP,0,0,0,0);
}

// ---- 查找目标窗口（EnumWindows 遍历） ----
struct FindCtx{
    HWND byClassTitle=nullptr;
    HWND byClass=nullptr;
    HWND byTitle=nullptr;
    QString cls;
    QString title;
};
inline BOOL CALLBACK _findTargetCb(HWND h,LPARAM lp){
    auto*c=(FindCtx*)lp;
    if(!IsWindowVisible(h))return TRUE;
    if(GetParent(h)!=0)return TRUE;
    wchar_t cn[512]={0},wt[512]={0};
    GetClassNameW(h,cn,512); GetWindowTextW(h,wt,512);
    QString cstr=QString::fromWCharArray(cn).toLower();
    QString tstr=QString::fromWCharArray(wt).toLower();
    bool clsMatch = !c->cls.isEmpty() && cstr==c->cls;
    bool titleMatch = !c->title.isEmpty() && tstr.contains(c->title);
    if(clsMatch && titleMatch && !c->byClassTitle)c->byClassTitle=h;
    else if(clsMatch && !c->byClass)c->byClass=h;
    else if(titleMatch && !c->byTitle)c->byTitle=h;
    return TRUE;
}
inline HWND findTargetWindow(const QString&cls,const QString&handleStr,const QString&title){
    if(!handleStr.isEmpty()){
        bool ok=false;
        qlonglong v=handleStr.toLongLong(&ok,16);
        if(ok){HWND h=(HWND)(quintptr)v; if(h && IsWindow(h))return h;}
        v=handleStr.toLongLong(&ok,10);
        if(ok){HWND h=(HWND)(quintptr)v; if(h && IsWindow(h))return h;}
    }
    if(cls.isEmpty()&&title.isEmpty())return nullptr;
    FindCtx ctx; ctx.cls=cls.toLower(); ctx.title=title.toLower();
    EnumWindows(_findTargetCb,(LPARAM)&ctx);
    if(ctx.byClassTitle)return ctx.byClassTitle;
    if(ctx.byClass)return ctx.byClass;
    if(ctx.byTitle)return ctx.byTitle;
    return nullptr;
}
inline QRect getWindowRect(HWND h){
    RECT r;
    if(h && GetWindowRect(h,&r))return QRect(r.left,r.top,r.right-r.left,r.bottom-r.top);
    return QRect();
}

inline QList<QPointF> parseSvgPathD(const QString& d){
    QList<QPointF> pts;
    QRegularExpression re("[MmLlHhVvCcSsQqTtAaZz]|-?\\d*\\.?\\d+(?:[eE][+-]?\\d+)?");
    auto it=re.globalMatch(d);
    QStringList tokens;
    while(it.hasNext())tokens.append(it.next().captured(0));
    int i=0;
    double cx=0,cy=0,sx=0,sy=0;
    QString lastCmd;
    auto num=[&]()->double{
        if(i>=tokens.size())return 0.0;
        double v=tokens[i].toDouble();i++;return v;
    };
    while(i<tokens.size()){
        QString cmd=tokens[i];
        if(!QRegularExpression("[A-Za-z]").match(cmd).hasMatch()){
            cmd=lastCmd;
            if(cmd.isEmpty())break;
        } else i++;
        lastCmd=cmd;
        if(cmd=="M"||cmd=="m"){
            double x=num(),y=num();
            if(cmd=="m"){x+=cx;y+=cy;}
            cx=x;cy=y;sx=x;sy=y;
            pts.append(QPointF(cx,cy));
            lastCmd=cmd=="M"?"L":"l";
        } else if(cmd=="L"||cmd=="l"){
            double x=num(),y=num();
            if(cmd=="l"){x+=cx;y+=cy;}
            cx=x;cy=y;
            pts.append(QPointF(cx,cy));
        } else if(cmd=="H"||cmd=="h"){
            double x=num();
            if(cmd=="h")x+=cx;
            cx=x;
            pts.append(QPointF(cx,cy));
        } else if(cmd=="V"||cmd=="v"){
            double y=num();
            if(cmd=="v")y+=cy;
            cy=y;
            pts.append(QPointF(cx,cy));
        } else if(cmd=="C"||cmd=="c"){
            double x1=num(),y1=num(),x2=num(),y2=num(),x=num(),y=num();
            if(cmd=="c"){x1+=cx;y1+=cy;x2+=cx;y2+=cy;x+=cx;y+=cy;}
            int samples=20;
            for(int j=1;j<=samples;j++){
                double u=double(j)/samples,mu=1-u;
                double m2=mu*mu,m3=m2*mu,u2=u*u,u3=u2*u;
                double px=m3*cx+3*m2*u*x1+3*mu*u2*x2+u3*x;
                double py=m3*cy+3*m2*u*y1+3*mu*u2*y2+u3*y;
                pts.append(QPointF(px,py));
            }
            cx=x;cy=y;
        } else if(cmd=="Q"||cmd=="q"){
            double x1=num(),y1=num(),x=num(),y=num();
            if(cmd=="q"){x1+=cx;y1+=cy;x+=cx;y+=cy;}
            int samples=20;
            for(int j=1;j<=samples;j++){
                double u=double(j)/samples,mu=1-u;
                double px=mu*mu*cx+2*mu*u*x1+u*u*x;
                double py=mu*mu*cy+2*mu*u*y1+u*u*y;
                pts.append(QPointF(px,py));
            }
            cx=x;cy=y;
        } else if(cmd=="A"||cmd=="a"){
            // 弧线简化：直接连到终点
            num();num();num();num();num();
            double x=num(),y=num();
            if(cmd=="a"){x+=cx;y+=cy;}
            pts.append(QPointF(x,y));
            cx=x;cy=y;
        } else if(cmd=="Z"||cmd=="z"){
            if(fabs(cx-sx)>1e-6||fabs(cy-sy)>1e-6)pts.append(QPointF(sx,sy));
            cx=sx;cy=sy;
        } else break;
    }
    return pts;
}

// ---- 移动窗口（区分 QWidget 和 video placeholder） ----
inline void moveWidget(QWidget*w,int x,int y){
    if(!w)return;
    QVariant v=w->property("_videoHwnd");
    if(v.isValid()){
        HWND h=(HWND)(quintptr)v.value<quintptr>();
        if(h && IsWindow(h)){
            SetWindowPos(h,NULL,x,y,0,0,SWP_NOSIZE|SWP_NOZORDER|SWP_NOACTIVATE);
        }
        return;
    }
    w->move(x,y);
}

// ---- 判断窗口是否是"数组槽位"窗口（用于排序） ----
inline int arraySlotIndex(QWidget*w){
    return w->property("_arraySlotIndex").toInt();
}

} // namespace cz

// ============================================================================
// 窗口外观辅助函数
// ============================================================================
namespace cz {

// 统一获取窗口矩形（视频代理用 HWND 实时位置，普通窗口用 QWidget 位置）
inline QRect widgetRect(QWidget* w) {
    if (!w) return QRect();
    QVariant v = w->property("_videoHwnd");
    if (v.isValid()) {
        HWND h = (HWND)(quintptr)v.value<quintptr>();
        if (h && IsWindow(h)) return getWindowRect(h);
    }
    return QRect(w->pos(), QSize(w->width(), w->height()));
}

// 统一判断窗口是否可见（视频代理用 HWND 可见性）
inline bool widgetVisible(QWidget* w) {
    if (!w) return false;
    QVariant v = w->property("_videoHwnd");
    if (v.isValid()) {
        HWND h = (HWND)(quintptr)v.value<quintptr>();
        return h && IsWindow(h) && IsWindowVisible(h);
    }
    return w->isVisible();
}

// 亚克力/云母效果
inline void enableAcrylic(HWND hwnd, unsigned int color = 0x33FFFFFF) {
    if (!hwnd) return;
    DWORD captionColor = 0x00FFFFFF;
    DWORD textColor = 0x00000000;
    DwmSetWindowAttribute(hwnd, 35, &captionColor, sizeof(captionColor));
    DwmSetWindowAttribute(hwnd, 36, &textColor, sizeof(textColor));
    struct ACCENTPOLICY { int nAccentState; int nFlags; int nColor; int nAnimationId; };
    struct WINCOMPATTRDATA { int nAttribute; PVOID pData; ULONG ulSize; };
    ACCENTPOLICY policy = {4, 0, (int)color, 0};
    WINCOMPATTRDATA data = {19, &policy, sizeof(policy)};
    auto func = (BOOL(WINAPI*)(HWND, WINCOMPATTRDATA*))
        GetProcAddress(GetModuleHandleW(L"user32.dll"), "SetWindowCompositionAttribute");
    if (func) func(hwnd, &data);
}

// 色键透明（抠掉 RGB(1,2,3)）
inline void applyColorKey(HWND hwnd, COLORREF keyColor = RGB(1,2,3)) {
    if (!hwnd) return;
    LONG_PTR ex = GetWindowLongPtrW(hwnd, GWL_EXSTYLE);
    SetWindowLongPtrW(hwnd, GWL_EXSTYLE, ex | WS_EX_LAYERED);
    SetLayeredWindowAttributes(hwnd, keyColor, 0, LWA_COLORKEY);
}

// 移除色键透明
inline void removeColorKey(HWND hwnd) {
    if (!hwnd) return;
    LONG_PTR ex = GetWindowLongPtrW(hwnd, GWL_EXSTYLE);
    SetWindowLongPtrW(hwnd, GWL_EXSTYLE, ex & ~WS_EX_LAYERED);
}

} // namespace cz

// ============================================================================
// 前向声明
// ============================================================================
class CzePlayer;
class TransitionManager;
class CommandExecutor;
class ArrayRuntime;
class AnimationTrackRuntime;
class AnimationTrack;
class EffectLayer;

// ============================================================================
// CzePlayer 主控（声明部分）
// ============================================================================
class CzePlayer : public QWidget {
    Q_OBJECT
public:
    QJsonArray notes,globalCommands,adjustLayers;
    QJsonObject classDataProject;
    QJsonObject metadata;
    bool running=true,preventNewWindows=false;
    int screenWidth=1920,screenHeight=1080;
    qint64 startMs=0;

    QList<QPointer<QWidget>> currentWindows;
    QHash<QString,QPointer<QWidget>> namedWindows;
    QHash<QString,QList<QPointer<QWidget>>> windowGroups,windowClasses;
    struct Geo{int x=0,y=0,w=0,h=0;};
    QHash<QString,Geo> classGeometryCache;

    QHash<QString,QPixmap> iconPixmaps;
    QHash<QString, QHash<QString, QPixmap>> _iconStylePixmaps;
    QHash<QString,QPixmap> imageCache;
    QPixmap get_icon_for_window_type(const QString& window_type, const QString& icon_style);
    TransitionManager*transitionManager=nullptr;
    CommandExecutor*commandExecutor=nullptr;
    ArrayRuntime*arrayRuntime=nullptr;
    AnimationTrackRuntime*trackRuntime=nullptr;

    QProcess*audioProcess=nullptr;
    QString audioFilePath;
    QProcess*videoProcess=nullptr;
    QHash<QString,QVariantMap> videoClasses;
    QTimer*videoMonitor=nullptr;

    // ===== 调整图层系统 =====
    QHash<int,QPointer<EffectLayer>> activeEffectLayers;
    QTimer*adjustLayerTimer=nullptr;

    // ===== mpv 壁纸 =====
    QProcess*mpvWallpaperProcess=nullptr;
    QTimer*mpvWallpaperLifetimeTimer=nullptr;

    // ===== 镜像克隆 =====
    QHash<QString, QStringList> mirrorCloneMap;

    // ===== 模类框对象池 =====
    QHash<QString, QList<QWidget*>> classWidgetPool;

    // ===== 嵌入数据占位符 =====
    QString czedataContent;

    // ===== 鼠标状态 =====
    bool mouseLeftHeld=false;
    QTimer*mouseMoveTimer=nullptr;
    int mMoveStep=0,mMoveSteps=30;
    QPoint mMoveStart,mMoveEnd;
    QString mMoveEasing,mMoveEndEvent;
    QPoint mMoveDragLast;

    // ===== 外部窗口动画管理 =====
    QHash<quintptr, QTimer*> externalAnims;

    QProcess* watchdogProcess = nullptr;
    HANDLE m_job = nullptr;
    void startWatchdog();
    void assignProcessToJob(qint64 pid);

    CzePlayer();
    ~CzePlayer();

    void run();
    void loadFromDict(const QJsonObject&d);
    void startPlay();
    void startAudio();
    void play();
    int getLife(const QJsonObject&note)const;
    void createWindowNow(const QJsonObject&note);
    QPoint calcPosition(const QJsonObject&pi,QSize sz);
    void playSound(const QString&type,const QString&custom);
    QString findImage(const QString&p)const;
    QString findVideo(const QString&p)const;
    QString findMpv()const;
    QWidget* createVideo(const QJsonObject&cze,int life,const QString&cls,const QString&grp,
                         const std::optional<QPoint>&arraySlot=std::nullopt);
    void applyMpvVideoWindowStyles(HWND hwnd,bool showInTaskbar,bool resizable,
                                   double opacity,const QJsonObject&ctrl,
                                   bool customSize,int cw,int ch,int px,int py);
    void startVideoMonitor();
    void stopVideoPlayer();
    void stopVideoPlayerForClass(const QString&cls);
    void exitProgram();

    void registerWindowGroup(QWidget*w,const QString&g);
    void registerWindowClass(QWidget*w,const QString&c);
    void removeWindow(QWidget*w);

    void killAllMpvProcesses();

    void startAdjustLayerTimer();
    void checkAdjustLayers();
    void activateAdjustLayersForClass(const QString&cls);
    void activateEffectLayer(const QJsonObject&layer);
    void deactivateEffectLayer(int layerId);
    void deactivateAdjustLayersForClass(const QString&cls);
    void clearAllEffectLayers();
    void bindAdjustLayerCleanup(QWidget*popup,const QString&cls);

    void showNotice(const QString&title,const QString&message,int timeoutMs);

    void doMouseEvent(const QString&eventType);
    QWidget* createClassPopup(const QJsonObject&cze, int life, const QString&cls, const QString&grp,
                              const QJsonObject&tr, const std::optional<QPoint>&arraySlot=std::nullopt);
    QWidget* buildClassWidget(const QJsonObject& classData, const QString& className);
};

// ============================================================================
// TransitionManager 入场/出场动画
// ============================================================================
class TransitionManager : public QObject {
    Q_OBJECT
public:
    explicit TransitionManager(QObject*p=nullptr):QObject(p){}

    static QEasingCurve::Type mapEasing(const QString&n){
        static const QHash<QString,QEasingCurve::Type> M={
            {"Linear",QEasingCurve::Linear},{"InQuad",QEasingCurve::InQuad},
            {"OutQuad",QEasingCurve::OutQuad},{"InOutQuad",QEasingCurve::InOutQuad},
            {"InCubic",QEasingCurve::InCubic},{"OutCubic",QEasingCurve::OutCubic},
            {"InOutCubic",QEasingCurve::InOutCubic},{"InExpo",QEasingCurve::InExpo},
            {"OutExpo",QEasingCurve::OutExpo},{"InOutExpo",QEasingCurve::InOutExpo},
            {"InElastic",QEasingCurve::InElastic},{"OutElastic",QEasingCurve::OutElastic},
            {"InOutElastic",QEasingCurve::InOutElastic},{"InBack",QEasingCurve::InBack},
            {"OutBack",QEasingCurve::OutBack},{"InOutBack",QEasingCurve::InOutBack},
            {"InBounce",QEasingCurve::InBounce},{"OutBounce",QEasingCurve::OutBounce},
            {"InOutBounce",QEasingCurve::InOutBounce}};
        return M.value(n,QEasingCurve::InOutQuad);
    }

    static QRect initialGeom(const QString&type,const QRect&tgt){
        QRect s=cz::screenGeom();
        int tx=tgt.x(),ty=tgt.y(),tw=tgt.width(),th=tgt.height();
        int sw=s.width(),sh=s.height();

        // 4 正方向
        if(type=="slide_left"||type=="bounce_left")   return QRect(-tw-100,ty,tw,th);
        if(type=="slide_right"||type=="bounce_right") return QRect(sw+100,ty,tw,th);
        if(type=="slide_top"||type=="bounce_top")     return QRect(tx,-th-100,tw,th);
        if(type=="slide_bottom"||type=="bounce_bottom")return QRect(tx,sh+100,tw,th);
        // 4 角
        if(type=="slide_topleft")     return QRect(-tw-100,-th-100,tw,th);
        if(type=="slide_topright")    return QRect(sw+100,-th-100,tw,th);
        if(type=="slide_bottomleft")  return QRect(-tw-100,sh+100,tw,th);
        if(type=="slide_bottomright") return QRect(sw+100,sh+100,tw,th);
        // elastic 8 方向
        if(type=="elastic_left")  return QRect(tx-tw,ty,tw,th);
        if(type=="elastic_right") return QRect(tx+tw,ty,tw,th);
        if(type=="elastic_top")   return QRect(tx,ty-th,tw,th);
        if(type=="elastic_bottom")return QRect(tx,ty+th,tw,th);
        if(type=="elastic_top_left")     return QRect(tx-tw,ty-th,tw,th);
        if(type=="elastic_top_right")    return QRect(tx+tw,ty-th,tw,th);
        if(type=="elastic_bottom_left")  return QRect(tx-tw,ty+th,tw,th);
        if(type=="elastic_bottom_right") return QRect(tx+tw,ty+th,tw,th);
        // micro_slide 8 方向
        if(type.startsWith("micro_slide_")){
            QString dir=type.mid(12); // 长度 12
            int dist=50;
            int ox=0,oy=0;
            if(dir=="left"||dir=="topleft"||dir=="bottomleft") ox=-dist;
            else if(dir=="right"||dir=="topright"||dir=="bottomright") ox=dist;
            if(dir=="top"||dir=="topleft"||dir=="topright") oy=-dist;
            else if(dir=="bottom"||dir=="bottomleft"||dir=="bottomright") oy=dist;
            return QRect(tx+ox,ty+oy,tw,th);
        }
        // expand 8 方向
        if(type.startsWith("expand_")){
            QString a=type.mid(7);
            if(a=="up")          return QRect(tx+tw/2,ty+th,0,0);
            if(a=="down")        return QRect(tx+tw/2,ty,0,0);
            if(a=="left")        return QRect(tx+tw,ty,0,th);
            if(a=="right")       return QRect(tx,ty,0,th);
            if(a=="topleft")     return QRect(tx,ty,0,0);
            if(a=="topright")    return QRect(tx+tw,ty,0,0);
            if(a=="bottomleft")  return QRect(tx,ty+th,0,0);
            if(a=="bottomright") return QRect(tx+tw,ty+th,0,0);
        }
        return tgt;
    }

    // 预应用入场首帧
    bool applyEnterInitial(QWidget*w,const QJsonObject&tr,
                           const QRect&target,double op){
        if(!w||tr.isEmpty())return false;
        QJsonObject e=tr.value("enter").toObject();
        if(e.isEmpty())e=tr;
        QString type=e.value("type").toString();
        if(type.isEmpty())return false;

        w->setProperty("_target_rect",target);
        w->setProperty("_target_opacity",op);
        w->setProperty("_enter_applied",true);

        int dist=e.value("distance").toInt(50);
        QRect ig=initialGeom(type,target);
        // micro_slide 用自定义 distance
        if(type.startsWith("micro_slide_")){
            int d=qBound(0,qMin(300,dist),300);
            QString dir=type.mid(12);
            int ox=0,oy=0;
            if(dir=="left"||dir=="topleft"||dir=="bottomleft")ox=-d;
            else if(dir=="right"||dir=="topright"||dir=="bottomright")ox=d;
            if(dir=="top"||dir=="topleft"||dir=="topright")oy=-d;
            else if(dir=="bottom"||dir=="bottomleft"||dir=="bottomright")oy=d;
            ig=QRect(target.x()+ox,target.y()+oy,target.width(),target.height());
        }
        if(type.startsWith("expand_")){
            w->setMinimumSize(0,0); w->setMaximumSize(16777215,16777215);
            for(auto*c:w->findChildren<QWidget*>())c->hide();
        }
        w->setGeometry(ig);
        // fade / flash / hard_flash 首帧透明
        bool isFade=(type=="fade"||type=="flash"||type=="hard_flash");
        w->setWindowOpacity(isFade?0.0:op);
        return true;
    }

    // 播放入场
    bool playEnter(QWidget*w,const QJsonObject&e,const QRect&target){
        if(!w||e.isEmpty())return false;
        QString type=e.value("type").toString();
        int dur=e.value("duration").toInt(500);
        auto ce=mapEasing(e.value("easing").toString("InOutQuad"));
        if(type.isEmpty())return false;

        if(!w->isVisible()) w->show();
        w->raise();

        if(type=="fade"){
            double op=w->property("_target_opacity").toDouble();
            if(op<=0)op=1.0;
            auto*a=new QPropertyAnimation(w,"windowOpacity",w);
            a->setDuration(dur); a->setStartValue(0.0); a->setEndValue(op);
            a->setEasingCurve(ce);
            a->start(QAbstractAnimation::DeleteWhenStopped);
        }
        else if(type.startsWith("micro_slide_")){
            QString dir=type.mid(12);
            int dist=qBound(0,qMin(300,e.value("distance").toInt(50)),300);
            QPoint cur=w->pos();
            // 起点已是首帧（applyEnterInitial 已生效）；终点从 _target_rect 取
            QRect tgt=w->property("_target_rect").toRect();
            if(!tgt.isValid())tgt=QRect(cur,QSize(w->width(),w->height()));
            auto*a=new QPropertyAnimation(w,"pos",w);
            a->setDuration(dur);
            a->setStartValue(cur);
            a->setEndValue(tgt.topLeft());
            a->setEasingCurve(QEasingCurve::OutQuad);  // 固定 OutQuad
            a->start(QAbstractAnimation::DeleteWhenStopped);
            Q_UNUSED(dir);Q_UNUSED(dist);
        }
        else if(type.startsWith("slide_")||type.startsWith("bounce_")){
            QRect tgt=w->property("_target_rect").toRect();
            if(!tgt.isValid())tgt=QRect(w->pos(),QSize(w->width(),w->height()));
            auto*a=new QPropertyAnimation(w,"pos",w);
            a->setDuration(dur);
            a->setStartValue(w->pos()); a->setEndValue(tgt.topLeft());
            if(type.startsWith("bounce_"))a->setEasingCurve(QEasingCurve::OutBounce);
            else a->setEasingCurve(ce);
            a->start(QAbstractAnimation::DeleteWhenStopped);
        }
        else if(type.startsWith("elastic_")){
            QRect tgt=w->property("_target_rect").toRect();
            if(!tgt.isValid())tgt=QRect(w->pos(),QSize(w->width(),w->height()));
            auto*a=new QPropertyAnimation(w,"pos",w);
            a->setDuration(int(dur*1.4));
            a->setStartValue(w->pos()); a->setEndValue(tgt.topLeft());
            a->setEasingCurve(QEasingCurve::OutElastic);
            a->start(QAbstractAnimation::DeleteWhenStopped);
        }
        else if(type.startsWith("expand_")){
            auto*a=new QPropertyAnimation(w,"geometry",w);
            a->setDuration(dur);
            a->setStartValue(w->geometry()); a->setEndValue(target);
            a->setEasingCurve(ce);
            QObject::connect(a,&QPropertyAnimation::finished,w,[w](){
                for(auto*c:w->findChildren<QWidget*>())c->show();
            });
            a->start(QAbstractAnimation::DeleteWhenStopped);
        }
        else if(type=="flash"){
            double op=w->property("_target_opacity").toDouble();
            if(op<=0)op=1.0;
            int steps=5;  // 3次亮灭 => 5步
            int stepMs=qMax(1,dur/steps);
            auto*seq=new QSequentialAnimationGroup(w);
            for(int i=0;i<steps;i++){
                auto*a=new QPropertyAnimation(w,"windowOpacity");
                a->setDuration(stepMs);
                if(i%2==0){a->setStartValue(0.0);a->setEndValue(op);}
                else{a->setStartValue(op);a->setEndValue(0.0);}
                a->setEasingCurve(QEasingCurve::Linear);
                seq->addAnimation(a);
            }
            QPointer<QWidget>ref(w);
            QObject::connect(seq,&QSequentialAnimationGroup::finished,w,[ref,op](){
                if(ref)ref->setWindowOpacity(op);
            });
            seq->start(QAbstractAnimation::DeleteWhenStopped);
        }
        else if(type=="hard_flash"){
            int steps=6; // 3次hide/show
            int stepMs=qMax(1,dur/steps);
            double op=w->property("_target_opacity").toDouble();
            if(op<=0)op=1.0;
            QPointer<QWidget>ref(w);
            auto tickPtr=std::make_shared<std::function<void(int)>>();
            *tickPtr=[ref,op,stepMs,tickPtr](int i){
                if(!ref)return;
                if(i>=6){ref->setWindowOpacity(op);ref->show();ref->raise();return;}
                if(i%2==0){ref->setWindowOpacity(op);ref->hide();}
                else{ref->setWindowOpacity(op);ref->show();ref->raise();}
                QTimer::singleShot(stepMs,[ref,op,stepMs,i,tickPtr](){(*tickPtr)(i+1);});
            };
            w->hide();
            (*tickPtr)(0);
        }
        return true;
    }

    // 播放出场
    bool playExit(QWidget*w,const QJsonObject&e,std::function<void()>done){
        if(!w){if(done)done();return false;}
        QString type=e.value("type").toString("fade");
        int dur=e.value("duration").toInt(500);
        auto ce=mapEasing(e.value("easing").toString("InOutQuad"));
        QPointer<QWidget>ref(w);
        auto safeDone=[ref,done](){if(ref&&done)done();};

        if(type=="fade"||type.isEmpty()){
            double op=w->property("_target_opacity").toDouble();
            if(op<=0)op=w->windowOpacity();
            auto*a=new QPropertyAnimation(w,"windowOpacity",w);
            a->setDuration(dur); a->setStartValue(op); a->setEndValue(0.0);
            a->setEasingCurve(ce);
            QObject::connect(a,&QPropertyAnimation::finished,w,safeDone);
            a->start(QAbstractAnimation::DeleteWhenStopped);
        }
        else if(type.startsWith("micro_slide_")){
            QString dir=type.mid(12);
            int dist=qBound(0,qMin(300,e.value("distance").toInt(50)),300);
            int ox=0,oy=0;
            if(dir=="left"||dir=="topleft"||dir=="bottomleft")ox=-dist;
            else if(dir=="right"||dir=="topright"||dir=="bottomright")ox=dist;
            if(dir=="top"||dir=="topleft"||dir=="topright")oy=-dist;
            else if(dir=="bottom"||dir=="bottomleft"||dir=="bottomright")oy=dist;
            QPoint cur=w->pos();
            auto*a=new QPropertyAnimation(w,"pos",w);
            a->setDuration(dur);
            a->setStartValue(cur);
            a->setEndValue(QPoint(cur.x()+ox,cur.y()+oy));
            a->setEasingCurve(QEasingCurve::InQuad);  // 固定 InQuad
            QObject::connect(a,&QPropertyAnimation::finished,w,safeDone);
            a->start(QAbstractAnimation::DeleteWhenStopped);
        }
        else if(type.startsWith("slide_")){
            QPoint c=w->pos();
            int W=w->width(),H=w->height();
            QString dir=type.mid(6);
            int sw=cz::screenW(),sh=cz::screenH();
            QPoint end=c;
            if(dir=="left")        end=QPoint(-W,c.y());
            else if(dir=="right")  end=QPoint(sw,c.y());
            else if(dir=="top")    end=QPoint(c.x(),-H);
            else if(dir=="bottom") end=QPoint(c.x(),sh);
            else if(dir=="topleft")     end=QPoint(-W,-H);
            else if(dir=="topright")    end=QPoint(sw,-H);
            else if(dir=="bottomleft")  end=QPoint(-W,sh);
            else if(dir=="bottomright") end=QPoint(sw,sh);
            auto*a=new QPropertyAnimation(w,"pos",w);
            a->setDuration(dur); a->setStartValue(c); a->setEndValue(end);
            a->setEasingCurve(ce);
            QObject::connect(a,&QPropertyAnimation::finished,w,safeDone);
            a->start(QAbstractAnimation::DeleteWhenStopped);
        }
        else if(type.startsWith("bounce_")){
            QString dir=type.mid(7);
            QPoint cur=w->pos();
            int W=w->width(),H=w->height();
            int sw=cz::screenW(),sh=cz::screenH();
            QPoint contact,out,final_;
            int jx=QRandomGenerator::global()->bounded(-20,21);
            int jy=QRandomGenerator::global()->bounded(-20,21);
            if(dir=="left"){
                contact=QPoint(0,cur.y());
                out=QPoint(-W,cur.y());
                final_=QPoint(-W-50,cur.y()+jy);
            } else if(dir=="right"){
                contact=QPoint(sw-W,cur.y());
                out=QPoint(sw,cur.y());
                final_=QPoint(sw+50,cur.y()+jy);
            } else if(dir=="top"){
                contact=QPoint(cur.x(),0);
                out=QPoint(cur.x(),-H);
                final_=QPoint(cur.x()+jx,-H-50);
            } else { // bottom
                contact=QPoint(cur.x(),sh-H);
                out=QPoint(cur.x(),sh);
                final_=QPoint(cur.x()+jx,sh+50);
            }
            auto*seq=new QSequentialAnimationGroup();
            auto*a1=new QPropertyAnimation(w,"pos");
            a1->setDuration(int(dur*0.5));
            a1->setStartValue(cur); a1->setEndValue(contact);
            a1->setEasingCurve(QEasingCurve::OutBounce);
            seq->addAnimation(a1);
            auto*a2=new QPropertyAnimation(w,"pos");
            a2->setDuration(int(dur*0.35));
            a2->setStartValue(contact); a2->setEndValue(out);
            a2->setEasingCurve(QEasingCurve::OutQuad);
            seq->addAnimation(a2);
            auto*a3=new QPropertyAnimation(w,"pos");
            a3->setDuration(int(dur*0.15));
            a3->setStartValue(out); a3->setEndValue(final_);
            a3->setEasingCurve(QEasingCurve::Linear);
            seq->addAnimation(a3);
            QObject::connect(seq,&QSequentialAnimationGroup::finished,w,safeDone);
            seq->start(QAbstractAnimation::DeleteWhenStopped);
        }
        else if(type.startsWith("elastic_")){
            QString dir=type.mid(8);
            QPoint cur=w->pos();
            int W=w->width(),H=w->height();
            QPoint end=cur;
            if(dir=="left")        end=QPoint(cur.x()-W,cur.y());
            else if(dir=="right")  end=QPoint(cur.x()+W,cur.y());
            else if(dir=="top")    end=QPoint(cur.x(),cur.y()-H);
            else if(dir=="bottom") end=QPoint(cur.x(),cur.y()+H);
            else if(dir=="top_left")     end=QPoint(cur.x()-W,cur.y()-H);
            else if(dir=="top_right")    end=QPoint(cur.x()+W,cur.y()-H);
            else if(dir=="bottom_left")  end=QPoint(cur.x()-W,cur.y()+H);
            else if(dir=="bottom_right") end=QPoint(cur.x()+W,cur.y()+H);

            int totalDur=int(dur*1.4);
            int fadeDur=80,fadeDelay=qMax(0,totalDur-fadeDur);
            double targetOp=w->property("_target_opacity").toDouble();
            if(targetOp<=0)targetOp=1.0;

            // 双完成检查
            auto state=std::make_shared<std::pair<bool,bool>>(false,false);
            auto checkDone=[state,safeDone](){
                if(state->first && state->second)safeDone();
            };

            auto*pa=new QPropertyAnimation(w,"pos",w);
            pa->setDuration(totalDur);
            pa->setStartValue(cur); pa->setEndValue(end);
            pa->setEasingCurve(QEasingCurve::InElastic);
            QObject::connect(pa,&QPropertyAnimation::finished,w,[state,checkDone](){
                state->first=true; checkDone();
            });
            pa->start(QAbstractAnimation::DeleteWhenStopped);

            QTimer::singleShot(fadeDelay,w,[ref,fadeDur,targetOp,state,checkDone](){
                if(!ref){state->second=true;checkDone();return;}
                auto*oa=new QPropertyAnimation(ref,"windowOpacity",ref);
                oa->setDuration(fadeDur);
                oa->setStartValue(targetOp);
                oa->setEndValue(0.0);
                oa->setEasingCurve(QEasingCurve::InOutQuad);
                QObject::connect(oa,&QPropertyAnimation::finished,ref,[state,checkDone](){
                    state->second=true; checkDone();
                });
                oa->start(QAbstractAnimation::DeleteWhenStopped);
            });
        }
        else if(type.startsWith("expand_")){
            QRect cur=w->geometry();
            QString a=type.mid(7);
            QRect end=cur;
            if(a=="up")          end=QRect(cur.x()+cur.width()/2,cur.y()+cur.height(),0,0);
            else if(a=="down")   end=QRect(cur.x()+cur.width()/2,cur.y(),0,0);
            else if(a=="left")   end=QRect(cur.x()+cur.width(),cur.y(),0,cur.height());
            else if(a=="right")  end=QRect(cur.x(),cur.y(),0,cur.height());
            else if(a=="topleft")     end=QRect(cur.x(),cur.y(),0,0);
            else if(a=="topright")    end=QRect(cur.x()+cur.width(),cur.y(),0,0);
            else if(a=="bottomleft")  end=QRect(cur.x(),cur.y()+cur.height(),0,0);
            else if(a=="bottomright") end=QRect(cur.x()+cur.width(),cur.y()+cur.height(),0,0);
            else end=QRect(cur.center(),QSize(0,0));
            auto*an=new QPropertyAnimation(w,"geometry",w);
            an->setDuration(dur);
            an->setStartValue(cur); an->setEndValue(end);
            an->setEasingCurve(QEasingCurve::InCubic);
            QObject::connect(an,&QPropertyAnimation::finished,w,safeDone);
            an->start(QAbstractAnimation::DeleteWhenStopped);
        }
        else if(type=="flash"){
            double op=w->property("_target_opacity").toDouble();
            if(op<=0)op=1.0;
            int steps=5;
            int stepMs=qMax(1,dur/steps);
            auto*seq=new QSequentialAnimationGroup();
            for(int i=0;i<steps;i++){
                auto*a=new QPropertyAnimation(w,"windowOpacity");
                a->setDuration(stepMs);
                if(i%2==0){a->setStartValue(op);a->setEndValue(0.0);}
                else{a->setStartValue(0.0);a->setEndValue(op);}
                a->setEasingCurve(QEasingCurve::Linear);
                seq->addAnimation(a);
            }
            QObject::connect(seq,&QSequentialAnimationGroup::finished,w,safeDone);
            seq->start(QAbstractAnimation::DeleteWhenStopped);
        }
        else if(type=="hard_flash"){
            int steps=6;
            int stepMs=qMax(1,dur/steps);
            double op=w->property("_target_opacity").toDouble();
            if(op<=0)op=1.0;
            auto tickPtr=std::make_shared<std::function<void(int)>>();
            *tickPtr=[ref,op,stepMs,safeDone,tickPtr](int i){
                if(!ref){safeDone();return;}
                if(i>=6){ref->setWindowOpacity(op);ref->hide();safeDone();return;}
                if(i%2==0){ref->setWindowOpacity(op);ref->show();ref->raise();}
                else{ref->setWindowOpacity(op);ref->hide();}
                QTimer::singleShot(stepMs,[ref,op,stepMs,i,safeDone,tickPtr](){(*tickPtr)(i+1);});
            };
            (*tickPtr)(0);
        }
        else { if(done)done(); }
        return true;
    }
};

// ============================================================================
// AnimationTrack - PR 风格位置轨道
// ============================================================================
class AnimationTrack {
public:
    struct Sub {
        QPointer<QWidget> w;
        int ax,ay,ww,hh;
        bool revH=false,revV=false;
    };
    CzePlayer* player;
    QString id,code,name;
    QJsonObject first;
    qint64 startMs=0;
    double duration=1.0;
    QString easing,position,posType,moveMode,origin;
    QString tgtClass,tgtHandle,tgtTitle;
    int baseX=0,baseY=0;
    bool boundaryRestrict=false;
    QHash<quintptr,Sub> subs;
    bool finished=false;
    int deltaX=0,deltaY=0; bool deltaInit=false;

    AnimationTrack(CzePlayer*_p,const QString&_id,const QString&_c,const QString&_n,
                   const QJsonArray&anims)
        :player(_p),id(_id),code(_c),name(_n){
        first=anims.isEmpty()?QJsonObject():anims[0].toObject();
        startMs=QDateTime::currentMSecsSinceEpoch();
        duration=qMax(0.05,cz::jd(first,"duration",1000)/1000.0);
        easing=cz::js(first,"easing","ease_in_out");
        position=cz::js(first,"position","0,0");
        posType=cz::js(first,"position_type","绝对位置");
        moveMode=cz::js(first,"move_mode","相对静止");
        origin=cz::js(first,"origin","screen");
        tgtClass=cz::js(first,"target_class");
        tgtHandle=cz::js(first,"target_handle");
        tgtTitle=cz::js(first,"target_title");
        boundaryRestrict=first.value("boundary_restrict").toBool(false);

        // origin=target 时解析目标窗口位置
        if(origin=="target"){
            HWND h=cz::findTargetWindow(tgtClass,tgtHandle,tgtTitle);
            if(h){
                QRect r=cz::getWindowRect(h);
                baseX=r.x(); baseY=r.y();
            } else if(!tgtClass.isEmpty() && player){
                auto it=player->classGeometryCache.find(tgtClass);
                if(it!=player->classGeometryCache.end()){
                    baseX=it->x; baseY=it->y;
                }
            }
        }
    }

    bool isFinished()const{
        return (QDateTime::currentMSecsSinceEpoch()-startMs)/1000.0>=duration;
    }
    double progress()const{
        return qBound(0.0,(QDateTime::currentMSecsSinceEpoch()-startMs)/1000.0/duration,1.0);
    }
    QPoint parseTarget()const{
        auto p=position.split(',');
        double x=p.size()>0?p[0].trimmed().toDouble():0;
        double y=p.size()>1?p[1].trimmed().toDouble():0;
        if(posType=="相对位置")
            return QPoint(int(x/100.0*cz::screenW()),int(y/100.0*cz::screenH()));
        return QPoint(int(x),int(y));
    }
    QPoint calcPos(const Sub&s,double t)const{
        double e=cz::ease(t,easing);
        QPoint tg=parseTarget();
        QPoint end=s.w?cz::widgetRect(s.w).topLeft():QPoint(0,0);
        if(origin=="self"){
            int ox=tg.x(),oy=tg.y();
            if(s.revH)ox=-ox;
            if(s.revV)oy=-oy;
            end=QPoint(s.ax+ox,s.ay+oy);
        } else if(origin=="target"){
            int ox=tg.x(),oy=tg.y();
            if(s.revH)ox=-ox;
            if(s.revV)oy=-oy;
            end=QPoint(baseX+ox,baseY+oy);
        } else if(moveMode=="集中目标"){
            end=QPoint(tg.x()-s.ww/2,tg.y()-s.hh/2);
            if(s.revH)end.setX(cz::screenW()-end.x()-s.ww);
            if(s.revV)end.setY(cz::screenH()-end.y()-s.hh);
        } else {
            if(!deltaInit){
                int dx=tg.x()-(s.ax+s.ww/2);
                int dy=tg.y()-(s.ay+s.hh/2);
                const_cast<AnimationTrack*>(this)->deltaX=dx;
                const_cast<AnimationTrack*>(this)->deltaY=dy;
                const_cast<AnimationTrack*>(this)->deltaInit=true;
            }
            int dx=deltaX,dy=deltaY;
            if(s.revH)dx=-dx;
            if(s.revV)dy=-dy;
            end=QPoint(s.ax+dx,s.ay+dy);
        }
        int nx=int(s.ax+(end.x()-s.ax)*e);
        int ny=int(s.ay+(end.y()-s.ay)*e);
        if(boundaryRestrict){
            nx=qBound(0,nx,qMax(0,cz::screenW()-s.ww));
            ny=qBound(0,ny,qMax(0,cz::screenH()-s.hh));
        }
        return QPoint(nx,ny);
    }
    void addSub(QWidget*w,int ax,int ay,int ww,int hh,bool rh=false,bool rv=false){
        quintptr k=(quintptr)w;
        if(subs.contains(k))return;
        Sub s{w,ax,ay,ww,hh,rh,rv};
        subs.insert(k,s);
        sync(w,progress());
    }
    void removeSub(QWidget*w){ subs.remove((quintptr)w); }
    bool has(QWidget*w)const{return subs.contains((quintptr)w);}
    QPoint peekPosition(int ax,int ay,int ww,int hh)const{
        Sub s{nullptr,ax,ay,ww,hh,false,false};
        return calcPos(s,progress());
    }
    void sync(QWidget*w,double t){
        auto it=subs.find((quintptr)w);
        if(it==subs.end()||!it->w)return;
        QPoint p=calcPos(*it,t);
        cz::moveWidget(it->w,p.x(),p.y());
    }
    void tick(){
        if(finished)return;
        double t=progress();
        for(auto it=subs.begin();it!=subs.end();++it){
            if(!it->w)continue;
            QPoint p=calcPos(*it,t);
            cz::moveWidget(it->w,p.x(),p.y());
        }
        if(t>=1.0)finished=true;
    }
};

// ============================================================================
// AnimationTrackRuntime - 轨道运行时
// ============================================================================
class AnimationTrackRuntime : public QObject {
    Q_OBJECT
public:
    CzePlayer*player;
    QHash<QString,AnimationTrack*> tracks;
    QHash<QString,AnimationTrack*> byTarget;
    QTimer*heart=nullptr;

    explicit AnimationTrackRuntime(CzePlayer*p):QObject(p),player(p){
        heart=new QTimer(this);
        heart->setInterval(16);
        connect(heart,&QTimer::timeout,this,&AnimationTrackRuntime::onBeat);
        heart->start();
    }

    static QString key(const QString&c,const QString&n){ return c+"|"+n; }

    QList<QWidget*> findVisibleWindows(const QString&code,const QString&name){
        QList<QWidget*> out;
        QList<QPointer<QWidget>>*bucket=nullptr;
        if(code=="group")bucket=&player->windowGroups[name];
        else if(code=="class")bucket=&player->windowClasses[name];
        if(!bucket)return out;
        for(auto&p:*bucket){
            if(!p)continue;
            // 视频占位符：用 hwnd 有效性判断
            if(p->property("_videoHwnd").isValid()){
                HWND h=(HWND)p->property("_videoHwnd").value<quintptr>();
                if(h && IsWindow(h)) out.append(p);
                continue;
            }
            if(p->isVisible())out.append(p);
        }
        return out;
    }

    AnimationTrack*create(const QString&code,const QString&name,const QJsonArray&anims){
        QString k=key(code,name);
        if(byTarget.contains(k)){
            auto*old=byTarget[k];
            old->finished=true;
            tracks.remove(old->id);
            delete old;
        }
        auto*t=new AnimationTrack(player,
            QString("t_%1_%2").arg(tracks.size()).arg(QDateTime::currentMSecsSinceEpoch()),
            code,name,anims);
        tracks.insert(t->id,t);
        byTarget.insert(k,t);

        // 立即订阅已存在窗口
        for(QWidget*w:findVisibleWindows(code,name)){
            t->addSub(w,w->x(),w->y(),w->width(),w->height());
        }
        return t;
    }
    AnimationTrack*find(const QString&code,const QString&name){
        return byTarget.value(key(code,name),nullptr);
    }
    // 返回 bool：有对应轨道返回 true
    bool subscribe(QWidget*w,const QString&code,const QString&name,
                   int ax,int ay,int ww,int hh,bool rh=false,bool rv=false){
        auto*t=find(code,name);
        if(!t)return false;
        if(t->isFinished()){
            t->addSub(w,ax,ay,ww,hh,rh,rv);
            t->sync(w,1.0);
            t->removeSub(w);
            return true;
        }
        t->addSub(w,ax,ay,ww,hh,rh,rv);
        return true;
    }
    void unsubscribe(QWidget*w){
        for(auto*t:tracks) t->removeSub(w);
    }
private:
    void onBeat(){
        qint64 now=QDateTime::currentMSecsSinceEpoch();
        QList<QString> dead;
        for(auto it=tracks.begin();it!=tracks.end();++it){
            auto*t=it.value();
            t->tick();
            if(t->finished && (now-t->startMs)/1000.0>t->duration+5.0)
                dead.append(it.key());
        }
        for(auto&k:dead){
            auto*t=tracks.take(k);
            if(t){ byTarget.remove(key(t->code,t->name)); delete t; }
        }
    }
};

// ============================================================================
// ArrayRuntime - 阵列运行时
// ============================================================================
class ArrayRuntime {
public:
    CzePlayer*player;
    QJsonArray arrays;
    QHash<QString,QJsonObject> groupToArray;
    QHash<QString,QList<QString>> slotList;
    QHash<QString,QPair<QString,int>> popMap;
    QHash<QString,QJsonObject> prevGroupArrays;
    QHash<QWidget*,QParallelAnimationGroup*> activeArrayAnims;

    explicit ArrayRuntime(CzePlayer*p):player(p){}

    void load(const QJsonArray&as){
        arrays=as;
        groupToArray.clear(); slotList.clear(); popMap.clear();
        prevGroupArrays.clear();
        for(const auto&v:as){
            auto a=v.toObject();
            auto gs=a.value("bound_groups").toArray();
            for(const auto&g:gs) if(g.isString())
                groupToArray.insert(g.toString(),a);
        }
    }
    bool captured(const QString&g)const{return groupToArray.contains(g);}
    QJsonObject getArray(const QString&g)const{return groupToArray.value(g);}

    int countNotes(const QString&g)const{
        int n=0;
        for(const auto&v:player->notes){
            auto c=v.toObject().value("cze_makers").toObject();
            if(c.value("window_group").toString()==g)n++;
        }
        return n;
    }

    std::optional<QPoint> allocate(const QString&g,const QString&pid){
        if(!groupToArray.contains(g))return std::nullopt;
        int N=countNotes(g); if(N<=0)return std::nullopt;
        if(!slotList.contains(g))slotList.insert(g,QList<QString>(N,QString()));
        auto&lst=slotList[g];
        int idx=-1;
        for(int i=0;i<lst.size();i++) if(lst[i].isEmpty()){idx=i;break;}
        if(idx<0){
            auto a=groupToArray[g];
            QString type=a.value("type").toString();
            if(type=="环形阵列"||type=="多边形阵列") idx=0;
            else { idx=lst.size(); lst.append(QString()); }
        }
        lst[idx]=pid;
        popMap[pid]={g,idx};
        auto pts=computePoints(groupToArray[g],N,g);
        if(idx<pts.size())return pts[idx];
        return std::nullopt;
    }
    void release(const QString&pid){
        if(!popMap.contains(pid))return;
        auto gp=popMap.take(pid);
        auto it=slotList.find(gp.first);
        if(it!=slotList.end()&&gp.second<it->size()) it->operator[](gp.second).clear();
    }

    // ---- 阵列原点解析（支持 screen/align/link/random） ----
    QPoint origin(const QJsonObject&a,const QString&g)const{
        int sw=cz::screenW(),sh=cz::screenH();
        QJsonObject pos;
        if(!g.isEmpty()){
            auto bp=a.value("bound_positions").toObject();
            if(bp.contains(g)) pos=bp.value(g).toObject();
        }
        if(pos.isEmpty()) pos=a.value("position").toObject();
        if(pos.isEmpty()) return QPoint(int(sw/2),int(sh/2));
        QString t=pos.value("type").toString("align");

        if(t=="screen"){
            auto sc=pos.value("screen_coords").toObject();
            if(sc.isEmpty())sc=pos.value("screen").toObject();
            if(sc.value("coord_type").toString("rel")=="abs")
                return QPoint(int(cz::jd(sc,"x_abs",sw/2)),int(cz::jd(sc,"y_abs",sh/2)));
            return QPoint(int(sw*cz::jd(sc,"x_rel",50)/100),int(sh*cz::jd(sc,"y_rel",50)/100));
        }
        if(t=="align"){
            auto ac=pos.value("align_coords").toObject();
            if(ac.isEmpty())ac=pos.value("align").toObject();
            QString d=ac.value("direction").toString(QString::fromUtf8("•"));
            int ox=int(cz::jd(ac,"x_abs",cz::jd(ac,"x_rel",0)));
            int oy=int(cz::jd(ac,"y_abs",cz::jd(ac,"y_rel",0)));
            static QHash<QString,QPair<double,double>> DM={
                {QString::fromUtf8("↖"),{0,0}},{QString::fromUtf8("←"),{0,.5}},
                {QString::fromUtf8("↙"),{0,1}},{QString::fromUtf8("↑"),{.5,0}},
                {QString::fromUtf8("•"),{.5,.5}},{QString::fromUtf8("→"),{1,.5}},
                {QString::fromUtf8("↗"),{1,0}},{QString::fromUtf8("↓"),{.5,1}},
                {QString::fromUtf8("↘"),{1,1}}};
            auto f=DM.value(d,{.5,.5});
            return QPoint(int(sw*f.first+ox),int(sh*f.second+oy));
        }
        if(t=="link"){
            auto lk=pos.value("link").toObject();
            if(lk.isEmpty())lk=pos.value("link_window").toObject();
            QString wkey=lk.value("window").toString(lk.value("window_name").toString());
            int offx=40,offy=40;
            QString lt=lk.value("type").toString("sys");
            if(lt!="sys"){
                int val=lk.value("add_value").toInt(20);
                if(lk.value("add_unit").toString("px")=="%"){offx=int(sw*val/100.0);offy=int(sh*val/100.0);}
                else {offx=offy=val;}
            }
            if(!wkey.isEmpty()){
                auto it=player->namedWindows.find(wkey);
                if(it!=player->namedWindows.end()&&it.value()){
                    return QPoint(it.value()->x()+offx,it.value()->y()+offy);
                }
                if(player->classGeometryCache.contains(wkey)){
                    auto c=player->classGeometryCache[wkey];
                    return QPoint(c.x+offx,c.y+offy);
                }
            }
            return QPoint(int(sw/2),int(sh/2));
        }
        if(t=="random"){
            int margin=100;
            int x=QRandomGenerator::global()->bounded(margin,qMax(margin+1,sw-margin));
            int y=QRandomGenerator::global()->bounded(margin,qMax(margin+1,sh-margin));
            return QPoint(x,y);
        }
        return QPoint(int(sw/2),int(sh/2));
    }

    QList<QPoint> bindingParams(int N,const QString&anchor)const{
        QList<QPoint> unused;
        QList<double> t_list;
        if(N<=0)return {};
        if(anchor==QString::fromUtf8("左")){
            for(int i=0;i<N;i++) t_list.append(N>1?double(i)/(N-1):0.0);
        } else if(anchor==QString::fromUtf8("右")){
            for(int i=0;i<N;i++) t_list.append(N>1?1.0-double(i)/(N-1):1.0);
        } else {
            if(N==1) t_list.append(0.5);
            else if(N%2==1){
                int h=N/2;
                for(int i=0;i<h;i++) t_list.append(double(i+1)/(h+1)*0.5);
                t_list.append(0.5);
                for(int i=0;i<h;i++) t_list.append(0.5+double(i+1)/(h+1)*0.5);
            } else {
                int h=N/2;
                for(int i=0;i<h;i++) t_list.append(double(i+0.5)/h*0.5);
                for(int i=0;i<h;i++) t_list.append(0.5+double(i+0.5)/h*0.5);
            }
        }
        QList<QPoint> out;
        // 借用 QPoint 传递 (t, 0)，不改变原 API
        for(double t:t_list) out.append(QPoint(int(t*1000000),0));
        Q_UNUSED(unused);
        return out;
    }
    QList<double> bindingParamsD(int N,const QString&anchor)const{
        QList<double> t_list;
        if(N<=0)return t_list;
        if(anchor==QString::fromUtf8("左")){
            for(int i=0;i<N;i++) t_list.append(N>1?double(i)/(N-1):0.0);
        } else if(anchor==QString::fromUtf8("右")){
            for(int i=0;i<N;i++) t_list.append(N>1?1.0-double(i)/(N-1):1.0);
        } else {
            if(N==1) t_list.append(0.5);
            else if(N%2==1){
                int h=N/2;
                for(int i=0;i<h;i++) t_list.append(double(i+1)/(h+1)*0.5);
                t_list.append(0.5);
                for(int i=0;i<h;i++) t_list.append(0.5+double(i+1)/(h+1)*0.5);
            } else {
                int h=N/2;
                for(int i=0;i<h;i++) t_list.append(double(i+0.5)/h*0.5);
                for(int i=0;i<h;i++) t_list.append(0.5+double(i+0.5)/h*0.5);
            }
        }
        return t_list;
    }

    QList<QPoint> computePoints(const QJsonObject&a,int N,const QString&g)const{
        QString t=a.value("type").toString("直线阵列");
        QPoint o=origin(a,g);
        double spacing=cz::jd(a.value("spacing").toObject(),"value",50);
        double angle=a.value("angle").toDouble(0);
        double rad=qDegreesToRadians(angle);

        if(t=="直线阵列"){
            QString anchor=a.value("anchor").toString(QString::fromUtf8("中"));
            double anchor_pos=0;
            if(anchor==QString::fromUtf8("左"))anchor_pos=-3*spacing;
            else if(anchor==QString::fromUtf8("右"))anchor_pos=3*spacing;
            double dx=cos(rad),dy=-sin(rad);
            double ax=o.x()+anchor_pos*dx;
            double ay=o.y()+anchor_pos*dy;

            double off_px=cz::jd(a.value("offset").toObject(),"value",0);
            double off_dx=dx*off_px,off_dy=dy*off_px;
            if(anchor==QString::fromUtf8("右")){off_dx=-off_dx;off_dy=-off_dy;}

            double ray_len=spacing*6;
            auto t_list=bindingParamsD(N,anchor);
            QList<QPoint> out;
            for(double tv:t_list){
                double px,py;
                if(anchor==QString::fromUtf8("中")){
                    px=ax+(tv-0.5)*2*ray_len*dx+off_dx;
                    py=ay+(tv-0.5)*2*ray_len*dy+off_dy;
                } else {
                    double sign=(anchor==QString::fromUtf8("左"))?1.0:-1.0;
                    px=ax+tv*ray_len*sign*dx+off_dx;
                    py=ay+tv*ray_len*sign*dy+off_dy;
                }
                out.append(QPoint(int(px),int(py)));
            }
            return out;
        }
        if(t=="环形阵列"){
            double rx=cz::jd(a,"radius_x",200)/2.0;
            double ry=cz::jd(a,"radius_y",200)/2.0;
            QList<QPoint> out;
            for(int i=0;i<N;i++){
                double aa=-M_PI/2+2*M_PI*i/N+rad;
                out.append(QPoint(int(o.x()+rx*cos(aa)),int(o.y()+ry*sin(aa))));
            }
            return out;
        }
        if(t=="多边形阵列"){
            double rx=cz::jd(a,"radius_x",200)/2.0;
            double ry=cz::jd(a,"radius_y",200)/2.0;
            int sides=qBound(3,cz::ji(a,"sides",6),30);
            QList<QPoint> verts;
            for(int i=0;i<sides;i++){
                double aa=i*2*M_PI/sides-M_PI/2+rad;
                verts.append(QPoint(int(o.x()+rx*cos(aa)),int(o.y()+ry*sin(aa))));
            }
            QList<double> el; double tot=0;
            for(int i=0;i<sides;i++){
                auto&v0=verts[i];auto&v1=verts[(i+1)%sides];
                double L=hypot(v1.x()-v0.x(),v1.y()-v0.y());
                el.append(L); tot+=L;
            }
            QList<QPoint> out;
            for(int k=0;k<N;k++){
                double d=k*tot/N; double acc=0;
                for(int i=0;i<sides;i++){
                    if(acc+el[i]>=d||i==sides-1){
                        double r=el[i]>0?(d-acc)/el[i]:0;
                        auto&v0=verts[i];auto&v1=verts[(i+1)%sides];
                        out.append(QPoint(int(v0.x()+r*(v1.x()-v0.x())),
                                          int(v0.y()+r*(v1.y()-v0.y()))));
                        break;
                    }
                    acc+=el[i];
                }
            }
            return out;
        }
        if(t=="贝塞尔曲线阵列"){
            auto anchors=a.value("anchors").toArray();
            if(anchors.size()<2)return {};
            double offsetPx=cz::jd(a.value("offset").toObject(),"value",0);
            double cosR=cos(rad),sinR=sin(rad);
            double scale=spacing/50.0; if(scale<=0)scale=1.0;
            struct Node{QPointF pos;QPointF hl;QPointF hr;};
            QList<Node> nodes;
            for(const auto&v:anchors){
                auto ao=v.toObject();
                QPointF ap(ao.value("x").toDouble(),ao.value("y").toDouble());
                auto hl=ao.value("hl").toArray();
                auto hr=ao.value("hr").toArray();
                double hlx=hl.size()>0?hl[0].toDouble():-40;
                double hly=hl.size()>1?hl[1].toDouble():0;
                double hrx=hr.size()>0?hr[0].toDouble():40;
                double hry=hr.size()>1?hr[1].toDouble():0;
                auto tf=[&](double px,double py)->QPointF{
                    double rx=px*cosR-py*sinR;
                    double ry=px*sinR+py*cosR;
                    return QPointF(o.x()+rx*scale,o.y()+ry*scale);
                };
                nodes.append({tf(ap.x(),ap.y()),
                              tf(ap.x()+hlx,ap.y()+hly),
                              tf(ap.x()+hrx,ap.y()+hry)});
            }
            QList<QPointF> flatCurve;
            for(int i=0;i<nodes.size()-1;i++){
                auto&n0=nodes[i];auto&n1=nodes[i+1];
                int samples=40;
                for(int j=0;j<=samples;j++){
                    double u=double(j)/samples,mu=1-u;
                    double m2=mu*mu,m3=m2*mu,u2=u*u,u3=u2*u;
                    double x=m3*n0.pos.x()+3*m2*u*n0.hr.x()+3*mu*u2*n1.hl.x()+u3*n1.pos.x();
                    double y=m3*n0.pos.y()+3*m2*u*n0.hr.y()+3*mu*u2*n1.hl.y()+u3*n1.pos.y();
                    flatCurve.append(QPointF(x,y));
                }
            }
            if(flatCurve.size()<2)return {};
            QPointF ds(1,0),de(1,0);
            for(int i=1;i<flatCurve.size();i++){
                double vx=flatCurve[i].x()-flatCurve[0].x();
                double vy=flatCurve[i].y()-flatCurve[0].y();
                double L=hypot(vx,vy);
                if(L>0.5){ds=QPointF(vx/L,vy/L);break;}
            }
            for(int i=flatCurve.size()-2;i>=0;i--){
                double vx=flatCurve.last().x()-flatCurve[i].x();
                double vy=flatCurve.last().y()-flatCurve[i].y();
                double L=hypot(vx,vy);
                if(L>0.5){de=QPointF(vx/L,vy/L);break;}
            }
            double sw=cz::screenW(),sh=cz::screenH();
            auto clipLen=[&](double ox,double oy,double dx,double dy)->double{
                double maxLen=hypot(sw,sh)*2;
                QList<double> cs;
                if(dx>1e-9)cs.append((sw-20-ox)/dx);
                else if(dx<-1e-9)cs.append((20-ox)/dx);
                if(dy>1e-9)cs.append((sh-20-oy)/dy);
                else if(dy<-1e-9)cs.append((20-oy)/dy);
                double m=maxLen;
                for(double c:cs)if(c>0)m=qMin(m,c);
                return m;
            };
            QList<QPointF> pre;
            {
                auto sp=flatCurve[0];
                double L=clipLen(sp.x(),sp.y(),-ds.x(),-ds.y());
                if(L>1){
                    int steps=qMax(10,int(L/5));
                    for(int i=steps;i>=1;i--){
                        double u=double(i)/steps;
                        pre.append(QPointF(sp.x()+u*L*(-ds.x()),sp.y()+u*L*(-ds.y())));
                    }
                }
            }
            QList<QPointF> post;
            {
                auto ep=flatCurve.last();
                double L=clipLen(ep.x(),ep.y(),de.x(),de.y());
                if(L>1){
                    int steps=qMax(10,int(L/5));
                    for(int i=1;i<=steps;i++){
                        double u=double(i)/steps;
                        post.append(QPointF(ep.x()+u*L*de.x(),ep.y()+u*L*de.y()));
                    }
                }
            }
            QList<QPointF> all=pre+flatCurve+post;
            if(all.size()<2)return {};
            QList<double> cum;cum.append(0);
            for(int i=1;i<all.size();i++){
                cum.append(cum.last()+hypot(all[i].x()-all[i-1].x(),
                                            all[i].y()-all[i-1].y()));
            }
            double total=cum.last();
            auto pointAt=[&](double pos)->QPointF{
                if(total<=0||all.size()<2)return QPointF(o.x(),o.y());
                if(pos<0){
                    auto st=all[0];double ol=-pos;
                    return QPointF(st.x()-ds.x()*ol,st.y()-ds.y()*ol);
                }
                if(pos>total){
                    auto en=all.last();double ol=pos-total;
                    return QPointF(en.x()+de.x()*ol,en.y()+de.y()*ol);
                }
                int lo=0,hi=cum.size()-1;
                while(lo<hi){int mid=(lo+hi)/2;if(cum[mid]<pos)lo=mid+1;else hi=mid;}
                if(lo<=0)return all[0];
                double seg=cum[lo]-cum[lo-1];
                double frac=seg>0?(pos-cum[lo-1])/seg:0;
                return QPointF(all[lo-1].x()+frac*(all[lo].x()-all[lo-1].x()),
                               all[lo-1].y()+frac*(all[lo].y()-all[lo-1].y()));
            };
            int preCount=pre.size();
            double curveStart=cum[preCount< cum.size()?preCount:0];
            int curveEndIdx=preCount+flatCurve.size()-1;
            double curveEnd=(curveEndIdx>=0&&curveEndIdx<cum.size())?cum[curveEndIdx]:total;
            double curveLen=qMax(0.0,curveEnd-curveStart);
            QString anchor=a.value("anchor").toString(QString::fromUtf8("中"));
            auto tList=bindingParamsD(N,anchor);
            if(anchor==QString::fromUtf8("右"))offsetPx=-offsetPx;
            QList<QPoint> out;
            for(double tv:tList){
                double arcPos=(curveLen>0)?curveStart+tv*curveLen:curveStart;
                arcPos+=offsetPx;
                auto p=pointAt(arcPos);
                out.append(QPoint(int(p.x()),int(p.y())));
            }
            return out;
        }
        if(t=="极坐标阵列"){
            auto pts=a.value("points").toArray();
            double scaleSp=spacing/50.0;
            double cosG=cos(rad),sinG=sin(rad);
            QList<QPoint> out;
            for(const auto&v:pts){
                auto po=v.toObject();
                double dx=po.value("dx").toDouble(0)*scaleSp;
                double dy=po.value("dy").toDouble(0)*scaleSp;
                double rx=dx*cosG-dy*sinG;
                double ry=dx*sinG+dy*cosG;
                out.append(QPoint(int(o.x()+rx),int(o.y()+ry)));
            }
            while(out.size()<N)out.append(QPoint(o.x(),o.y()));
            return out.mid(0,N);
        }
        if(t=="SVG阵列"){
            QString svgB64=a.value("svg_data").toString();
            if(svgB64.isEmpty())return QList<QPoint>(N,QPoint(o.x(),o.y()));
            QByteArray svgBytes=QByteArray::fromBase64(svgB64.toUtf8());
            double svgScale=a.value("scale").toDouble(1.0);
            if(svgScale<=0)svgScale=1.0;
            double cosG=cos(rad),sinG=sin(rad);

            QList<QList<QPointF>> paths;
            double vbX=0,vbY=0,vbW=0,vbH=0;bool gotVB=false;
            QXmlStreamReader xml(svgBytes);
            while(!xml.atEnd() && !xml.hasError()){
                xml.readNext();
                if(!xml.isStartElement())continue;
                QString tag=xml.name().toString().toLower();
                auto attrs=xml.attributes();
                if(tag=="svg"){
                    QString vb=attrs.value("viewBox").toString();
                    if(!vb.isEmpty()){
                        auto parts=vb.split(QRegularExpression("[\\s,]+"),Qt::SkipEmptyParts);
                        if(parts.size()==4){
                            vbX=parts[0].toDouble();vbY=parts[1].toDouble();
                            vbW=parts[2].toDouble();vbH=parts[3].toDouble();
                            gotVB=true;
                        }
                    }
                } else if(tag=="path"){
                    QString d=attrs.value("d").toString();
                    if(!d.isEmpty()){
                        auto pts=cz::parseSvgPathD(d);
                        if(pts.size()>=2)paths.append(pts);
                    }
                } else if(tag=="circle"){
                    double cx=attrs.value("cx").toDouble(0);
                    double cy=attrs.value("cy").toDouble(0);
                    double r=attrs.value("r").toDouble(0);
                    if(r>0){
                        QList<QPointF> pts;
                        for(int i=0;i<=36;i++){
                            double ang=i*2*M_PI/36;
                            pts.append(QPointF(cx+r*cos(ang),cy+r*sin(ang)));
                        }
                        paths.append(pts);
                    }
                } else if(tag=="ellipse"){
                    double cx=attrs.value("cx").toDouble(0);
                    double cy=attrs.value("cy").toDouble(0);
                    double rx=attrs.value("rx").toDouble(0);
                    double ry=attrs.value("ry").toDouble(0);
                    if(rx>0&&ry>0){
                        QList<QPointF> pts;
                        for(int i=0;i<=36;i++){
                            double ang=i*2*M_PI/36;
                            pts.append(QPointF(cx+rx*cos(ang),cy+ry*sin(ang)));
                        }
                        paths.append(pts);
                    }
                } else if(tag=="rect"){
                    double x=attrs.value("x").toDouble(0);
                    double y=attrs.value("y").toDouble(0);
                    double w=attrs.value("width").toDouble(0);
                    double h=attrs.value("height").toDouble(0);
                    if(w>0&&h>0){
                        paths.append(QList<QPointF>{QPointF(x,y),QPointF(x+w,y),
                                                    QPointF(x+w,y+h),QPointF(x,y+h),QPointF(x,y)});
                    }
                } else if(tag=="line"){
                    double x1=attrs.value("x1").toDouble(0);
                    double y1=attrs.value("y1").toDouble(0);
                    double x2=attrs.value("x2").toDouble(0);
                    double y2=attrs.value("y2").toDouble(0);
                    paths.append(QList<QPointF>{QPointF(x1,y1),QPointF(x2,y2)});
                } else if(tag=="polyline"||tag=="polygon"){
                    QString pstr=attrs.value("points").toString();
                    QRegularExpression re("-?\\d*\\.?\\d+(?:[eE][+-]?\\d+)?");
                    auto it=re.globalMatch(pstr);
                    QList<double> vals;
                    while(it.hasNext())vals.append(it.next().captured(0).toDouble());
                    QList<QPointF> pts;
                    for(int i=0;i+1<vals.size();i+=2)pts.append(QPointF(vals[i],vals[i+1]));
                    if(tag=="polygon"&&!pts.isEmpty())pts.append(pts[0]);
                    if(pts.size()>=2)paths.append(pts);
                }
            }
            if(paths.isEmpty())return QList<QPoint>(N,QPoint(o.x(),o.y()));
            double ccx=vbX+vbW/2,ccy=vbY+vbH/2;
            if(!gotVB){
                double minX=1e9,maxX=-1e9,minY=1e9,maxY=-1e9;
                for(const auto&p:paths){
                    for(const auto&pt:p){
                        if(pt.x()<minX)minX=pt.x();
                        if(pt.x()>maxX)maxX=pt.x();
                        if(pt.y()<minY)minY=pt.y();
                        if(pt.y()>maxY)maxY=pt.y();
                    }
                }
                ccx=(minX+maxX)/2;ccy=(minY+maxY)/2;
            }
            int M=paths.size();
            int base=N/M,extra=N%M;
            QList<QPoint> out;
            for(int pi=0;pi<M;pi++){
                int k=base+(pi<extra?1:0);
                if(k<=0)continue;
                const auto&p=paths[pi];
                if(p.size()<2){out.append(QPoint(o.x(),o.y()));continue;}
                QList<double> cum;cum.append(0);
                for(int i=1;i<p.size();i++){
                    cum.append(cum.last()+hypot(p[i].x()-p[i-1].x(),p[i].y()-p[i-1].y()));
                }
                double tot=cum.last();
                if(tot<=1e-6){out.append(QPoint(o.x(),o.y()));continue;}
                for(int jj=0;jj<k;jj++){
                    double target=(jj+0.5)/k*tot;
                    int lo=0,hi=cum.size()-1;
                    while(lo<hi){int mid=(lo+hi)/2;if(cum[mid]<target)lo=mid+1;else hi=mid;}
                    double rx,ry;
                    if(lo<=0){rx=p[0].x();ry=p[0].y();}
                    else{
                        double seg=cum[lo]-cum[lo-1];
                        double frac=seg>0?(target-cum[lo-1])/seg:0;
                        rx=p[lo-1].x()+frac*(p[lo].x()-p[lo-1].x());
                        ry=p[lo-1].y()+frac*(p[lo].y()-p[lo-1].y());
                    }
                    double lx=rx-ccx,ly=ry-ccy;
                    double sx=lx*svgScale,sy=ly*svgScale;
                    double fx=o.x()+sx*cosG-sy*sinG;
                    double fy=o.y()+sx*sinG+sy*cosG;
                    out.append(QPoint(int(fx),int(fy)));
                }
            }
            while(out.size()<N)out.append(QPoint(o.x(),o.y()));
            return out.mid(0,N);
        }
        qWarning()<<"[ArrayRuntime] 阵列类型暂不支持:"<<t;
        return {};
    }

    // ---- 重排当前可见弹窗（对齐 Python 版 apply_array_transform 核心） ----
    void applyArrayTransform(const QJsonObject&arrayDef,int durationMs){
        QString g=arrayDef.value("group").toString();
        if(g.isEmpty())return;
        QString arrType=arrayDef.value("type").toString(arrayDef.value("array_type").toString("直线阵列"));
        QJsonObject ad=arrayDef;
        ad["type"]=arrType;
        durationMs=qBound(50,durationMs,5000);
        QString easing=ad.value("easing").toString("ease_in_out");

        // 保存旧阵列
        QJsonObject old=groupToArray.value(g);
        if(!old.isEmpty()) prevGroupArrays[g]=old;

        groupToArray[g]=ad;

        // 拿当前该编组可见弹窗（按 _arraySlotIndex 排序）
        QList<QWidget*> popups;
        QList<QPointer<QWidget>>*bucket=&player->windowGroups[g];
        for(auto&p:*bucket){
            if(!p)continue;
            if(!cz::widgetVisible(p))continue;
            if(p->property("_arrayGroupName").toString()!=g)continue;
            popups.append(p);
        }
        std::sort(popups.begin(),popups.end(),[](QWidget*a,QWidget*b){
            return cz::arraySlotIndex(a)<cz::arraySlotIndex(b);
        });
        if(popups.isEmpty())return;

        double oldAngle=old.value("angle").toDouble(0);
        double newAngle=ad.value("angle").toDouble(0);
        double delta=newAngle-oldAngle;

        if(qAbs(delta)>1e-6){
            // 逐帧旋转
            animateArrayRotation(popups,old,ad,g,durationMs,easing);
        } else {
            // 直线插值
            int N=popups.size();
            auto pts=computePoints(ad,N,g);
            QList<QPair<QWidget*,QPoint>> targets;
            for(int i=0;i<popups.size();i++){
                if(i>=pts.size())break;
                QWidget*w=popups[i];
                int tb=0;
                if(!w->property("_videoHwnd").isValid()){
                    QStyle*st=w->style();
                    if(st)tb=st->pixelMetric(QStyle::PM_TitleBarHeight);
                    if(tb<=0)tb=30;
                }
                int tx=pts[i].x()-w->width()/2;
                int ty=pts[i].y()-w->height()/2+tb;
                targets.append({w,QPoint(tx,ty)});
            }
            animatePopupsToTargets(targets,durationMs,easing);
        }
    }

    void animatePopupsToTargets(const QList<QPair<QWidget*,QPoint>>&targets,
                                int durationMs,const QString&easing){
        if(targets.isEmpty())return;
        durationMs=qBound(50,durationMs,5000);
        auto easingType=TransitionManager::mapEasing(easing);
        QHash<int,QEasingCurve::Type> em={
            {0,QEasingCurve::Linear},{1,QEasingCurve::InQuad},
            {2,QEasingCurve::OutQuad},{3,QEasingCurve::InOutQuad}};
        Q_UNUSED(em);

        QParallelAnimationGroup*group=new QParallelAnimationGroup();
        for(auto&pair:targets){
            QWidget*w=pair.first;
            QPoint end=pair.second;
            if(!w)continue;
            // 打断旧动画
            if(activeArrayAnims.contains(w)){
                activeArrayAnims[w]->stop();
                activeArrayAnims[w]->deleteLater();
                activeArrayAnims.remove(w);
            }
            if(w->property("_videoHwnd").isValid()){
                cz::moveWidget(w,end.x(),end.y());
                continue;
            }
            auto*a=new QPropertyAnimation(w,"pos");
            a->setDuration(durationMs);
            a->setStartValue(w->pos());
            a->setEndValue(end);
            a->setEasingCurve(easingType);
            group->addAnimation(a);
            activeArrayAnims[w]=group;
        }
        if(group->animationCount()==0){delete group;return;}
        QObject::connect(group,&QParallelAnimationGroup::finished,[this,group](){
            for(auto it=activeArrayAnims.begin();it!=activeArrayAnims.end();){
                if(it.value()==group)it=activeArrayAnims.erase(it);
                else ++it;
            }
            group->deleteLater();
        });
        group->start();
    }

    void animateArrayRotation(const QList<QWidget*>&popups,const QJsonObject&arrOld,
                              const QJsonObject&arrNew,const QString&g,
                              int durationMs,const QString&easing){
        Q_UNUSED(easing);
        if(popups.isEmpty())return;
        double oldAngle=arrOld.value("angle").toDouble(0);
        double newAngle=arrNew.value("angle").toDouble(0);
        double delta=newAngle-oldAngle;
        if(qAbs(delta)<1e-9){ return; }

        QPoint origin_=origin(arrOld,g);
        int N=popups.size();

        // 起点：优先读每个弹窗的当前位置
        QList<QPoint> startPoints;
        bool useCur=true;
        for(QWidget*w:popups){
            if(!w){useCur=false;break;}
            int tb=0;
            if(!w->property("_videoHwnd").isValid()){
                QStyle*st=w->style();
                if(st)tb=st->pixelMetric(QStyle::PM_TitleBarHeight);
                if(tb<=0)tb=30;
            }
            QRect r=cz::widgetRect(w);
            startPoints.append(QPoint(r.x()+r.width()/2,r.y()+r.height()/2-tb));
        }
        if(!useCur){
            startPoints=computePoints(arrOld,N,g);
            QList<QPoint> tmp;
            for(QWidget*w:popups){
                if(tmp.size()>=startPoints.size())break;
                tmp.append(startPoints[tmp.size()]);
            }
            startPoints=tmp;
        }

        QElapsedTimer elapsed; elapsed.start();
        int totalFrames=qMax(1,durationMs/16);
        auto*driver=popups.first();
        auto state=std::make_shared<int>(0);
        auto lastPoints=std::make_shared<QList<QPoint>>(startPoints);
        QPointer<QWidget>driverRef(driver);
        auto timer=new QTimer();

        QList<QPointer<QWidget>> refs;
        QList<int>ws,hs,tbs;
        for(QWidget*w:popups){
            refs.append(w);
            QRect r=cz::widgetRect(w);
            ws.append(r.width());
            hs.append(r.height());
            int tb=0;
            if(w && !w->property("_videoHwnd").isValid()){
                QStyle*st=w->style();
                if(st)tb=st->pixelMetric(QStyle::PM_TitleBarHeight);
                if(tb<=0)tb=30;
            }
            tbs.append(tb);
        }

        QObject::connect(timer,&QTimer::timeout,[=](){
            if(!driverRef){timer->stop();timer->deleteLater();return;}
            int f=*state;
            double t=durationMs>0?double(elapsed.elapsed())/durationMs:1.0;
            if(t>1.0)t=1.0;
            double eased=cz::ease(t,easing);
            double curAngle=oldAngle+delta*eased;
            double rotDeg=curAngle-oldAngle;
            double rad=qDegreesToRadians(rotDeg);
            double cr=cos(rad),sr=sin(rad);

            QList<QPoint> curPoints;
            for(int i=0;i<startPoints.size();i++){
                double dx=startPoints[i].x()-origin_.x();
                double dy=startPoints[i].y()-origin_.y();
                curPoints.append(QPoint(int(origin_.x()+dx*cr-dy*sr),
                                        int(origin_.y()+dx*sr+dy*cr)));
            }
            *lastPoints=curPoints;

            for(int i=0;i<refs.size();i++){
                QWidget*w=refs[i]; if(!w)continue;
                if(!cz::widgetVisible(w))continue;
                if(i>=curPoints.size())continue;
                int tx=curPoints[i].x()-ws[i]/2;
                int ty=curPoints[i].y()-hs[i]/2+tbs[i];
                cz::moveWidget(w,tx,ty);
            }

            (*state)++;
            if(*state>totalFrames || t>=1.0){
                timer->stop();
                timer->deleteLater();
            }
        });
        timer->setInterval(16);
        timer->start();

        // 打断旧的重排动画
        for(QWidget*w:popups){
            if(activeArrayAnims.contains(w)){
                activeArrayAnims[w]->stop();
                activeArrayAnims[w]->deleteLater();
                activeArrayAnims.remove(w);
            }
        }
    }
};

// ============================================================================
// EffectLayer - 特效滤镜层（含像素化/复古/边框角标/鼠标拦截）
// ============================================================================
class EffectLayer : public QWidget {
    Q_OBJECT
public:
    QString mode="故障";
    int glitchStrength=10,pixelSize=8,intensity=5;
    bool useLocal=true,borderEnabled=true;
    bool interceptEnabled=false;
    QRect effectRect;
    QColor glitchColor{0,255,0},offsetColor{255,0,255},blockColor{0,255,255};
    int scrollOff=0;
    QTimer*timer;

    EffectLayer(QWidget*p=nullptr):QWidget(p){
        setWindowFlags(Qt::FramelessWindowHint|Qt::WindowStaysOnTopHint|Qt::Tool);
        setAttribute(Qt::WA_TranslucentBackground);
        setAttribute(Qt::WA_TransparentForMouseEvents,true);
        setAttribute(Qt::WA_NoSystemBackground,false);
        setStyleSheet("background:transparent;");
        auto*s=QApplication::primaryScreen();
        setGeometry(s?s->geometry():QRect(0,0,1920,1080));
        effectRect=QRect(cz::screenW()/4,cz::screenH()/4,cz::screenW()/3,cz::screenH()/3);
        timer=new QTimer(this);
        connect(timer,&QTimer::timeout,this,[this](){
            if(mode=="扫描线")scrollOff=(scrollOff+2)%100;
            update();
        });
        timer->start(50);
    }
    void setEffectRectPercent(double xp,double yp,double wp,double hp){
        int sw=cz::screenW(),sh=cz::screenH();
        int w=int(sw*wp/100),h=int(sh*hp/100);
        int x=int(sw*xp/100),y=int(sh*yp/100);
        x=qBound(0,x,qMax(0,sw-w)); y=qBound(0,y,qMax(0,sh-h));
        effectRect=QRect(x,y,w,h);
        update();
    }
    void setGlitchColors(const QColor&main,const QColor&off,const QColor&blk){
        glitchColor=main;offsetColor=off;blockColor=blk;
        update();
    }
    void setBorderEnabled(bool b){borderEnabled=b;update();}
    void setInterceptEnabled(bool b){
        if(interceptEnabled==b)return;
        interceptEnabled=b;
        if(b){
            setAttribute(Qt::WA_TransparentForMouseEvents,false);
            setMouseTracking(true);
            setFocusPolicy(Qt::StrongFocus);
        } else {
            setAttribute(Qt::WA_TransparentForMouseEvents,true);
            setMouseTracking(false);
            setFocusPolicy(Qt::NoFocus);
        }
        hide(); show(); raise(); activateWindow(); update();
    }

    void paintEvent(QPaintEvent*)override{
        QPainter p(this);
        p.setCompositionMode(QPainter::CompositionMode_Source);
        p.fillRect(rect(),QColor(0,0,0,0));
        p.setCompositionMode(QPainter::CompositionMode_SourceOver);
        if(useLocal)p.setClipRect(effectRect);
        if(mode=="故障")drawGlitch(p);
        else if(mode=="扫描线")drawScanlines(p);
        else if(mode=="噪点")drawNoise(p);
        else if(mode=="颜色覆盖")drawColorOverlay(p);
        else if(mode=="像素化")drawPixelate(p);
        else if(mode=="复古")drawVintage(p);
        if(useLocal)p.setClipRect(QRect(0,0,width(),height()));
        if(useLocal&&borderEnabled&&mode!="无"){
            // 虚线框
            p.setOpacity(0.6);
            p.setPen(QPen(QColor(255,255,255,180),2,Qt::DashLine));
            p.setBrush(Qt::NoBrush);
            p.drawRect(effectRect);
            // 角标
            p.setOpacity(1.0);
            QPen pen2(QColor(255,255,255,200),2);
            p.setPen(pen2);
            QRect r=effectRect;
            int cs=10;
            p.drawLine(r.left(),r.top()+cs,r.left(),r.top());
            p.drawLine(r.left(),r.top(),r.left()+cs,r.top());
            p.drawLine(r.right()-cs,r.top(),r.right(),r.top());
            p.drawLine(r.right(),r.top(),r.right(),r.top()+cs);
            p.drawLine(r.left(),r.bottom()-cs,r.left(),r.bottom());
            p.drawLine(r.left(),r.bottom(),r.left()+cs,r.bottom());
            p.drawLine(r.right()-cs,r.bottom(),r.right(),r.bottom());
            p.drawLine(r.right(),r.bottom(),r.right(),r.bottom()-cs);
        }
    }
    void mousePressEvent(QMouseEvent*e)override{
        if(interceptEnabled)e->accept(); else QWidget::mousePressEvent(e);
    }
    void mouseReleaseEvent(QMouseEvent*e)override{
        if(interceptEnabled)e->accept(); else QWidget::mouseReleaseEvent(e);
    }
    void mouseMoveEvent(QMouseEvent*e)override{
        if(interceptEnabled)e->accept(); else QWidget::mouseMoveEvent(e);
    }
private:
    void drawGlitch(QPainter&p){
        int w=width(),h=height();
        int off=int(glitchStrength*1.2);
        p.setOpacity(0.25);
        p.fillRect(off,0,w,h,QColor(offsetColor.red(),offsetColor.green(),offsetColor.blue(),60));
        p.fillRect(-off,0,w,h,QColor(offsetColor.red(),offsetColor.green(),offsetColor.blue(),60));
        p.fillRect(0,off,w,h,QColor(glitchColor.red(),glitchColor.green(),glitchColor.blue(),40));
        p.setOpacity(1.0);
        int nb=int(6+glitchStrength*0.5);
        for(int i=0;i<nb;i++){
            int x=QRandomGenerator::global()->bounded(w);
            int y=QRandomGenerator::global()->bounded(h);
            int bw=15+QRandomGenerator::global()->bounded(55);
            int bh=2+QRandomGenerator::global()->bounded(10);
            p.fillRect(x,y,bw,bh,QColor(blockColor.red(),blockColor.green(),blockColor.blue(),50));
        }
    }
    void drawScanlines(QPainter&p){
        int sp=qBound(2,20/qMax(1,intensity)*2,40);
        int o=scrollOff%sp;
        p.setPen(QPen(QColor(0,0,0,80)));
        for(int y=-sp+o;y<height();y+=sp)p.drawLine(0,y,width(),y);
        p.setPen(QPen(QColor(255,255,255,20)));
        for(int y=-sp+o+sp/2;y<height();y+=sp)p.drawLine(0,y,width(),y);
    }
    void drawNoise(QPainter&p){
        int num=qBound(50,width()*height()/2000*intensity*3/10,5000);
        for(int i=0;i<num;i++){
            int x=QRandomGenerator::global()->bounded(width());
            int y=QRandomGenerator::global()->bounded(height());
            p.fillRect(x,y,1,1,QColor(QRandomGenerator::global()->bounded(256),
                                      QRandomGenerator::global()->bounded(256),
                                      QRandomGenerator::global()->bounded(256),60));
        }
    }
    void drawColorOverlay(QPainter&p){
        int a=qBound(0,int(intensity*7),255);
        p.setOpacity(a/255.0);
        p.fillRect(rect(),glitchColor);
        p.setOpacity(1.0);
    }
    void drawPixelate(QPainter&p){
        int size=qMax(4,pixelSize);
        int w=width(),h=height();
        p.setPen(QPen(QColor(0,0,0,60),1));
        for(int x=0;x<w;x+=size)p.drawLine(x,0,x,h);
        for(int y=0;y<h;y+=size)p.drawLine(0,y,w,y);
        for(int x=0;x<w;x+=size*2){
            for(int y=0;y<h;y+=size*2){
                if(QRandomGenerator::global()->bounded(100)<15){
                    QColor c(QRandomGenerator::global()->bounded(256),
                             QRandomGenerator::global()->bounded(256),
                             QRandomGenerator::global()->bounded(256),35);
                    p.fillRect(x,y,size,size,c);
                }
            }
        }
    }
    void drawVintage(QPainter&p){
        int w=width(),h=height();
        p.setCompositionMode(QPainter::CompositionMode_SourceOver);
        p.setOpacity(0.05*intensity);
        p.fillRect(0,0,w,h,QColor(200,120,50,100));
        p.setOpacity(0.03*intensity);
        QRadialGradient grad(w/2.0,h/2.0,qMax(w,h)/2.0);
        grad.setColorAt(0,QColor(0,0,0,0));
        grad.setColorAt(0.7,QColor(0,0,0,0));
        grad.setColorAt(1,QColor(0,0,0,150));
        p.setBrush(QBrush(grad));
        p.setPen(Qt::NoPen);
        p.drawRect(0,0,w,h);
        p.setOpacity(1.0);
    }
};

// ============================================================================
// RegularPopup / ImagePopup 类声明（先声明，后实现在 CommandExecutor 之后）
// ============================================================================
class RegularPopup : public QWidget {
    Q_OBJECT
public:
    CzePlayer*player;
    QJsonObject cze,transition;
    QString cls,group;
    double targetOpacity=1.0;
    QRect targetRect;
    bool closing=false,animPlaying=false;
    bool lifeTimerStarted=false;
    bool _isClosing=false;
    QPoint dragPos; bool dragging=false;

    bool _useColorKey=false;
    bool _colorKeyApplied=false;
    bool _materialApplied=false;
    int _cachedLifeMs=0;

    RegularPopup(CzePlayer*p,const QJsonObject&c,const QString&content,
                 const QString&type,int lifeMs,const QString&cl,
                 const QString&grp,const QJsonObject&tr,QWidget*parent=nullptr);
    void closeWindow();
    int getLife_helper() const;
protected:
    void paintEvent(QPaintEvent*)override;
    void showEvent(QShowEvent*)override;
    void closeEvent(QCloseEvent*)override;
    void mousePressEvent(QMouseEvent*)override;
    void mouseMoveEvent(QMouseEvent*)override;
};

class ImagePopup : public QWidget {
    Q_OBJECT
public:
    CzePlayer*player;
    QJsonObject cze,transition;
    QString cls,group;
    double targetOpacity=1.0;
    QRect targetRect;
    bool closing=false,animPlaying=false;
    bool lifeTimerStarted=false;
    bool _isClosing=false;
    QPoint dragPos; bool dragging=false;
    QMovie*movie=nullptr;
    QLabel*imgLbl=nullptr;
    int tw=0,th=0;

    // 镂空
    bool hollowEnabled=false;
    QString hollowMode="alpha";
    QColor hollowColor{0,255,0};

    bool _useColorKey=false;
    bool _colorKeyApplied=false;
    bool _materialApplied=false;
    int _cachedLifeMs=0;

    // GIF 手动播放
    QList<QImage> gifFrames;
    QList<int> gifDurations;
    QTimer* gifTimer=nullptr;
    int gifIndex=0;

    ImagePopup(CzePlayer*p,const QJsonObject&c,const QString&title,int lifeMs,
               const QString&cl,const QString&grp,const QPoint&pos,
               const QJsonObject&tr,QWidget*parent=nullptr);
    void closeWindow();
protected:
    void paintEvent(QPaintEvent*)override;
    void showEvent(QShowEvent*)override;
    void closeEvent(QCloseEvent*)override;
    void mousePressEvent(QMouseEvent*)override;
    void mouseMoveEvent(QMouseEvent*)override;
private:
    QPixmap applyHollowToPixmap(const QPixmap&pm);
    void startGifTimer();
};

// ============================================================================
// CommandExecutor - 全局命令执行
// ============================================================================
class CommandExecutor : public QObject {
    Q_OBJECT
public:
    CzePlayer*player;
    explicit CommandExecutor(CzePlayer*p):QObject(p),player(p){}

    void executeCommand(const QString&cmd){
        QString c=cmd,params;
        int idx=c.indexOf(':');
        if(idx>=0){ params=c.mid(idx+1); c=c.left(idx); }
        c=c.trimmed(); params=params.trimmed();

        if(c=="exit_program")         exitProgram();
        else if(c=="close_all_popups")closeAllPopups();
        else if(c=="close_class_popups")closeClassPopups(params);
        else if(c=="close_group_popups")closeGroupPopups(params);
        else if(c=="focus_window")    focusWindow(params);
        else if(c=="show_desktop")    showDesktop();
        else if(c=="start_menu")      startMenu();
        else if(c=="mouse_move")      mouseMove(params);
        else if(c=="simulate_keypress")simulateKey(params);
        else if(c=="type_text")       typeText(params);
        else if(c=="set_wallpaper")   setWallpaper(params);
        else if(c=="custom_cmd")      customCmd(params);
        else if(c=="window_animation")windowAnim(params);
        else if(c=="array_transform") arrayTransform(params);
        else if(c=="close_video")     closeVideo(params);
        else if(c=="mirror_clone_group") {
            auto m=QRegularExpression("data=(.+)").match(params);
            if(m.hasMatch()){
                QJsonDocument doc=QJsonDocument::fromJson(m.captured(1).toUtf8());
                QJsonObject data=doc.object();
                QString src=data.value("source_group").toString();
                QString tgt=data.value("target_group").toString();
                if(!src.isEmpty() && !tgt.isEmpty()){
                    // ===== 记下源组的第一个音符时间（用于判断跟随/快照模式） =====
                    qint64 firstStartMs=-1;
                    QJsonArray srcNotes;
                    for(const auto&v:player->notes){
                        auto n=v.toObject();
                        auto c=n.value("cze_makers").toObject();
                        if(c.value("window_group").toString()==src){
                            srcNotes.append(n);
                            qint64 t=qint64(cz::jd(n,"start_s",0)*1000);
                            if(firstStartMs<0 || t<firstStartMs)firstStartMs=t;
                        }
                    }
                    qint64 elapsedMs=QDateTime::currentMSecsSinceEpoch()-player->startMs;
                    if(elapsedMs<=firstStartMs){
                        // ===== 跟随模式：注册监听 =====
                        player->mirrorCloneMap[src].append(tgt);
                        qDebug()<<"  [镜像克隆] 跟随模式注册:"<<src<<"->"<<tgt;
                    } else {
                        // ===== 快照模式：立即克隆当前存活窗口（简化版） =====
                        qDebug()<<"  [镜像克隆] 快照模式（简化版）:"<<src<<"->"<<tgt;
                        qint64 baseStart=firstStartMs>=0?firstStartMs:elapsedMs;
                        for(const auto&v:srcNotes){
                            auto srcNote=v.toObject();
                            auto srcCze=srcNote.value("cze_makers").toObject();
                            // 算偏移：源音符 start_s - 第一个音符 start_s
                            qint64 noteMs=qint64(cz::jd(srcNote,"start_s",0)*1000);
                            qint64 delayMs=noteMs-baseStart;
                            if(delayMs<0)delayMs=0;
                            QJsonObject cloneNote=srcNote;
                            QJsonObject cloneCze=srcCze;
                            cloneCze["window_group"]=tgt;
                            QString oldCls=cloneCze.value("window_class").toString();
                            if(!oldCls.isEmpty()){
                                cloneCze["window_class"]=oldCls+"@clone_"+tgt;
                            }
                            cloneNote["cze_makers"]=cloneCze;
                            cloneNote["__is_clone"]=true;
                            QJsonObject finalNote=cloneNote;
                            QTimer::singleShot(int(delayMs),player,[player=this->player,finalNote](){
                                player->createWindowNow(finalNote);
                            });
                        }
                    }
                }
            }
        }
        else qDebug()<<"未知命令:"<<c;
    }

    void exitProgram(){
        QMetaObject::invokeMethod(player,[this](){ player->exitProgram(); });
    }
    void closeAllPopups(){
        player->killAllMpvProcesses();
        player->stopVideoPlayer();

        auto wins = player->currentWindows;
        QList<QPointer<QWidget>> targets;
        for(auto w : wins){
            if(!w) continue;
            if(w->property("_videoHwnd").isValid()) continue;
            targets.append(w);
        }

        if(targets.isEmpty()){
            player->currentWindows.clear();
            player->namedWindows.clear();
            player->windowGroups.clear();
            player->windowClasses.clear();
            return;
        }

        auto listPtr = std::make_shared<QList<QPointer<QWidget>>>(targets);
        auto idxPtr = std::make_shared<int>(0);
        auto stepPtr = std::make_shared<std::function<void()>>();
        *stepPtr = [this, listPtr, idxPtr, stepPtr](){
            while(*idxPtr < listPtr->size()){
                QPointer<QWidget> wp = (*listPtr)[*idxPtr];
                (*idxPtr)++;
                if(!wp) continue;
                if(wp->inherits("RegularPopup")){
                    QMetaObject::invokeMethod(wp.data(), "closeWindow", Qt::QueuedConnection);
                } else if(wp->inherits("ImagePopup")){
                    QMetaObject::invokeMethod(wp.data(), "closeWindow", Qt::QueuedConnection);
                } else {
                    wp->close();
                }
                QTimer::singleShot(400, this, [stepPtr](){ (*stepPtr)(); });
                return;
            }
            player->currentWindows.clear();
            player->namedWindows.clear();
            player->windowGroups.clear();
            player->windowClasses.clear();
        };
        QTimer::singleShot(0, this, [stepPtr](){ (*stepPtr)(); });
    }
    void closeClassPopups(const QString&params){
        QString cls,mode="class",winCls,winHandle,winTitle;
        for(auto&s:params.split(':')){
            if(s.startsWith("class="))cls=s.mid(6);
            else if(s.startsWith("mode="))mode=s.mid(5);
            else if(s.startsWith("win_class="))winCls=s.mid(10);
            else if(s.startsWith("win_handle="))winHandle=s.mid(11);
            else if(s.startsWith("win_title="))winTitle=s.mid(10);
        }
        // ===== 分支1：第三方窗口 =====
        if(mode=="window"){
            HWND hwnd=cz::findTargetWindow(winCls,winHandle,winTitle);
            if(!hwnd)return;
            DWORD pid=0;
            GetWindowThreadProcessId(hwnd,&pid);
            PostMessage(hwnd,WM_CLOSE,0,0);
            for(int i=0;i<10;i++){
                QThread::msleep(100);
                QApplication::processEvents();
                if(!IsWindow(hwnd))return;
            }
            if(pid){
                HANDLE hp=OpenProcess(PROCESS_TERMINATE,FALSE,pid);
                if(hp){TerminateProcess(hp,0);CloseHandle(hp);}
            }
            return;
        }
        if(cls.isEmpty())return;
        // ===== 分支2：先查视频 =====
        if(player->videoClasses.contains(cls)){
            player->stopVideoPlayerForClass(cls);
            return;
        }
        // ===== 分支3：namedWindows =====
        if(player->namedWindows.contains(cls)){
            auto w=player->namedWindows[cls];
            if(w){
                if(w->property("_videoHwnd").isValid()){
                    player->stopVideoPlayerForClass(cls);
                } else if(w->inherits("RegularPopup")){
                    QMetaObject::invokeMethod(w,"closeWindow",Qt::QueuedConnection);
                } else if(w->inherits("ImagePopup")){
                    QMetaObject::invokeMethod(w,"closeWindow",Qt::QueuedConnection);
                } else {
                    w->close();
                }
            }
            player->namedWindows.remove(cls);
            return;
        }
        // ===== 分支4：windowClasses 兜底 =====
        if(player->windowClasses.contains(cls)){
            auto lst=player->windowClasses.value(cls);
            for(auto&w:lst){
                if(!w)continue;
                if(w->property("_videoHwnd").isValid())continue;
                if(w->inherits("RegularPopup")){
                    QMetaObject::invokeMethod(w.data(),"closeWindow",Qt::QueuedConnection);
                } else if(w->inherits("ImagePopup")){
                    QMetaObject::invokeMethod(w.data(),"closeWindow",Qt::QueuedConnection);
                } else {
                    w->close();
                }
            }
        }
    }
    void closeGroupPopups(const QString&params){
        QString g;
        bool sequential=true;
        for(auto&s:params.split(':')){
            if(s.startsWith("group="))g=s.mid(6);
            else if(s.startsWith("sequential="))
                sequential=(s.mid(11).toLower()=="true"||s.mid(11)=="1");
        }
        if(g.isEmpty())return;
        if(!player->windowGroups.contains(g))return;
        auto lst=player->windowGroups.value(g);
        player->windowGroups.remove(g);

        auto listPtr=std::make_shared<QList<QPointer<QWidget>>>(lst);
        auto idxPtr=std::make_shared<int>(0);
        auto stepPtr=std::make_shared<std::function<void()>>();
        *stepPtr=[this,listPtr,idxPtr,sequential,stepPtr](){
            while(*idxPtr<listPtr->size()){
                QPointer<QWidget> wp=(*listPtr)[*idxPtr];
                (*idxPtr)++;
                if(!wp)continue;
                if(wp->property("_videoHwnd").isValid()){
                    QString key=wp->property("_videoKey").toString();
                    if(!key.isEmpty())player->stopVideoPlayerForClass(key);
                    if(sequential){QTimer::singleShot(400,this,[stepPtr](){(*stepPtr)();});return;}
                    continue;
                }
                if(wp->inherits("RegularPopup")){
                    QMetaObject::invokeMethod(wp.data(),"closeWindow",Qt::QueuedConnection);
                } else if(wp->inherits("ImagePopup")){
                    QMetaObject::invokeMethod(wp.data(),"closeWindow",Qt::QueuedConnection);
                } else {
                    wp->close();
                }
                if(sequential){QTimer::singleShot(400,this,[stepPtr](){(*stepPtr)();});return;}
            }
        };
        QTimer::singleShot(0,this,[stepPtr](){(*stepPtr)();});
    }
    void focusWindow(const QString&params){
        QString mode="class",cls,winCls,winHandle,winTitle;
        bool topmost=true;
        for(auto&s:params.split(':')){
            if(s.startsWith("mode="))mode=s.mid(5);
            else if(s.startsWith("class="))cls=s.mid(6);
            else if(s.startsWith("win_class="))winCls=s.mid(10);
            else if(s.startsWith("win_handle="))winHandle=s.mid(11);
            else if(s.startsWith("win_title="))winTitle=s.mid(10);
            else if(s.startsWith("topmost="))topmost=(s.mid(8).toLower()=="true");
        }
        HWND hwnd=nullptr;
        if(mode=="window"){
            hwnd=cz::findTargetWindow(winCls,winHandle,winTitle);
        } else {
            if(cls.isEmpty())return;
            if(player->namedWindows.contains(cls)){
                auto w=player->namedWindows[cls];
                if(w){hwnd=(HWND)w->winId();}
            }
            if(!hwnd && player->windowClasses.contains(cls)){
                for(auto&p:player->windowClasses[cls]){
                    if(p){hwnd=(HWND)p->winId();break;}
                }
            }
        }
        if(!hwnd)return;
        ShowWindow(hwnd,SW_RESTORE);
        SetForegroundWindow(hwnd);
        HWND insAfter=topmost?HWND_TOPMOST:HWND_NOTOPMOST;
        SetWindowPos(hwnd,insAfter,0,0,0,0,SWP_NOMOVE|SWP_NOSIZE|SWP_NOACTIVATE);
    }
    void showDesktop(){
        keybd_event(VK_LWIN,0,0,0); keybd_event('D',0,0,0);
        keybd_event('D',0,KEYEVENTF_KEYUP,0); keybd_event(VK_LWIN,0,KEYEVENTF_KEYUP,0);
    }
    void startMenu(){
        keybd_event(VK_LWIN,0,0,0); keybd_event(VK_LWIN,0,KEYEVENTF_KEYUP,0);
    }

    // ---- mouse_move 完整版 ----
    void mouseMove(const QString&params){
        double x=0,y=0;
        bool originRel=false, targetWin=false;
        QString targetCls,targetHandle,targetTitle;
        QString startEv="none",endEv="none",easingCode="ease_in_out";
        for(auto&seg:params.split(';')){
            QString s=seg.trimmed();
            if(s.isEmpty())continue;
            if(s.contains(',') && !s.contains('=')){
                auto p=s.split(',');
                x=p[0].trimmed().toDouble(); y=p[1].trimmed().toDouble();
            } else if(s.contains('=')){
                QString k=s.section('=',0,0).trimmed();
                QString v=s.section('=',1).trimmed();
                if(k=="origin"&&v=="relative")originRel=true;
                else if(k=="target"&&v=="window")targetWin=true;
                else if(k=="class")targetCls=v;
                else if(k=="handle")targetHandle=v;
                else if(k=="title")targetTitle=v;
                else if(k=="start")startEv=v;
                else if(k=="end")endEv=v;
                else if(k=="easing")easingCode=v;
            }
        }
        POINT cur; GetCursorPos(&cur);
        QPoint start(cur.x,cur.y);
        QPoint end;
        if(targetWin){
            HWND hwnd=cz::findTargetWindow(targetCls,targetHandle,targetTitle);
            if(!hwnd)return;
            QRect r=cz::getWindowRect(hwnd);
            end=QPoint(r.x()+int(x),r.y()+int(y));
        } else if(originRel){
            end=QPoint(start.x()+int(x),start.y()+int(y));
        } else {
            end=QPoint(int(x),int(y));
        }

        // start 事件
        if(startEv!="none")player->doMouseEvent(startEv);

        // 逐帧移动
        player->mMoveStart=start;
        player->mMoveEnd=end;
        player->mMoveEasing=easingCode;
        player->mMoveEndEvent=endEv;
        player->mMoveStep=0;
        player->mMoveSteps=30;
        player->mMoveDragLast=start;
        if(player->mouseMoveTimer){player->mouseMoveTimer->stop();player->mouseMoveTimer->deleteLater();}
        player->mouseMoveTimer=new QTimer(player);
        player->mouseMoveTimer->setInterval(16);
        QObject::connect(player->mouseMoveTimer,&QTimer::timeout,player,[this](){
            CzePlayer*p=player;
            if(!p)return;
            p->mMoveStep++;
            double t=double(p->mMoveStep)/p->mMoveSteps;
            if(t>1.0)t=1.0;
            double e;
            if(p->mMoveEasing=="ease_in")e=t*t;
            else if(p->mMoveEasing=="ease_out")e=1-(1-t)*(1-t);
            else if(p->mMoveEasing=="ease_in_out"){
                if(t<0.5)e=2*t*t;
                else{ double u=t*2-1; e=1-(1-u)*(1-u)/2; }
            } else e=t;
            int nx=int(p->mMoveStart.x()+(p->mMoveEnd.x()-p->mMoveStart.x())*e);
            int ny=int(p->mMoveStart.y()+(p->mMoveEnd.y()-p->mMoveStart.y())*e);

            if(p->mouseLeftHeld){
                MOUSEINPUT mi{};
                int dx=nx-p->mMoveDragLast.x();
                int dy=ny-p->mMoveDragLast.y();
                if(dx||dy){
                    mi.dx=dx; mi.dy=dy; mi.dwFlags=MOUSEEVENTF_MOVE;
                    INPUT inp{}; inp.type=INPUT_MOUSE; inp.mi=mi;
                    SendInput(1,&inp,sizeof(INPUT));
                    p->mMoveDragLast=QPoint(nx,ny);
                }
            } else {
                SetCursorPos(nx,ny);
            }
            if(p->mMoveStep>=p->mMoveSteps){
                p->mouseMoveTimer->stop();
                if(!p->mMoveEndEvent.isEmpty()&&p->mMoveEndEvent!="none"){
                    p->doMouseEvent(p->mMoveEndEvent);
                } else if(p->mouseLeftHeld){
                    if(!(GetAsyncKeyState(VK_LBUTTON)&0x8000)){
                        mouse_event(MOUSEEVENTF_LEFTDOWN,0,0,0,0);
                    }
                }
            }
        });
        player->mouseMoveTimer->start();
    }

    // ---- simulate_keypress ----
    void simulateKey(const QString&params){
        QString p=params.trimmed();
        // 先判断 test.py 风格 Alt+单字符
        QRegularExpression re("^alt\\+([a-z0-9])$",QRegularExpression::CaseInsensitiveOption);
        auto m=re.match(p);
        if(m.hasMatch()){
            QString k=m.captured(1).toLower();
            static QHash<QString,QString> mp={
                {"r","cmd"},{"e","explorer"},{"t","taskmgr"},
                {"i","ms-settings:"},{"c","control"},{"d","cmd"},
                {"l","rundll32.exe user32.dll,LockWorkStation"},
                {"q","calc"},{"n","notepad"},{"s","snippingtool"}
            };
            if(mp.contains(k)){
                QString c=mp[k];
                if(c.startsWith("rundll32"))QProcess::startDetached("rundll32.exe",{"user32.dll,LockWorkStation"});
                else if(c.contains("ms-settings:"))QProcess::startDetached("cmd.exe",{"/c","start",c});
                else QProcess::startDetached("cmd.exe",{"/c","start",c});
                return;
            }
            return;
        }
        if(p.toLower()=="alt+f4"){
            keybd_event(VK_MENU,0,0,0);
            keybd_event(VK_F4,0,0,0);
            QThread::msleep(50);
            keybd_event(VK_F4,0,KEYEVENTF_KEYUP,0);
            keybd_event(VK_MENU,0,KEYEVENTF_KEYUP,0);
            return;
        }
        if(p.toLower()=="alt+f5"){
            QProcess::startDetached("shutdown",{"/r","/t","0"});
            return;
        }

        // 通用修饰键组合
        QStringList keys=p.split('+');
        QList<BYTE> mods;
        for(int i=0;i<keys.size()-1;i++){
            QString k=keys[i].trimmed();
            if(k=="Ctrl"||k=="Control"){ keybd_event(VK_CONTROL,0,0,0); mods.append(VK_CONTROL); }
            else if(k=="Alt"){ keybd_event(VK_MENU,0,0,0); mods.append(VK_MENU); }
            else if(k=="Shift"){ keybd_event(VK_SHIFT,0,0,0); mods.append(VK_SHIFT); }
            else if(k=="Windows"){ keybd_event(VK_LWIN,0,0,0); mods.append(VK_LWIN); }
        }
        QString main=keys.last().trimmed();
        BYTE vk=0;
        if(main.size()==1&&main[0].isLetter())vk=main.toUpper()[0].toLatin1();
        else if(main.size()==1&&main[0].isDigit())vk=main[0].toLatin1();
        else if(main.startsWith("F")){ int n=main.mid(1).toInt(); if(n>=1&&n<=12)vk=VK_F1+n-1; }
        else if(main=="Enter")vk=VK_RETURN;
        else if(main=="Escape")vk=VK_ESCAPE;
        else if(main=="Tab")vk=VK_TAB;
        else if(main=="Space")vk=VK_SPACE;
        else if(main=="Backspace")vk=VK_BACK;
        else if(main=="Delete")vk=VK_DELETE;
        else if(main=="Insert")vk=VK_INSERT;
        else if(main=="Home")vk=VK_HOME;
        else if(main=="End")vk=VK_END;
        else if(main=="PageUp")vk=VK_PRIOR;
        else if(main=="PageDown")vk=VK_NEXT;
        else if(main=="Up")vk=VK_UP;
        else if(main=="Down")vk=VK_DOWN;
        else if(main=="Left")vk=VK_LEFT;
        else if(main=="Right")vk=VK_RIGHT;
        if(vk){
            keybd_event(vk,0,0,0);
            QThread::msleep(50);
            keybd_event(vk,0,KEYEVENTF_KEYUP,0);
        }
        for(auto m2:mods) keybd_event(m2,0,KEYEVENTF_KEYUP,0);
    }
    void typeText(const QString&params){
        QString content; int interval=200;
        auto m=QRegularExpression("content=(.+?)(?:;interval=|$)").match(params);
        if(m.hasMatch()){
            QString raw=m.captured(1).trimmed();
            QJsonDocument doc=QJsonDocument::fromJson(raw.toUtf8());
            if(doc.isNull()){
                if(raw.startsWith('"')&&raw.endsWith('"'))content=raw.mid(1,raw.size()-2);
                else content=raw;
            }
            else if(doc.isArray()){
                auto arr=doc.array();
                QStringList parts;
                for(const auto&v:arr)parts.append(v.toString());
                content=parts.join("");
            }
            else if(doc.isObject()){
                content=doc.object().value("text").toString(raw);
            }
            else {
                content=doc.toVariant().toString();
            }
        }
        auto mi=QRegularExpression("interval=(\\d+)").match(params);
        if(mi.hasMatch())interval=mi.captured(1).toInt();
        if(content.isEmpty())return;

        QThread*th=QThread::create([content,interval](){
            for(QChar ch:content){
                INPUT inp[2]={};
                inp[0].type=INPUT_KEYBOARD;
                inp[0].ki.wScan=ch.unicode();
                inp[0].ki.dwFlags=KEYEVENTF_UNICODE;
                inp[1].type=INPUT_KEYBOARD;
                inp[1].ki.wScan=ch.unicode();
                inp[1].ki.dwFlags=KEYEVENTF_UNICODE|KEYEVENTF_KEYUP;
                SendInput(2,inp,sizeof(INPUT));
                QThread::msleep(interval);
            }
        });
        th->start();
        QObject::connect(th,&QThread::finished,th,&QThread::deleteLater);
    }

    // ---- set_wallpaper（图片 + mpv 视频壁纸） ----
    void setWallpaper(const QString&params){
        QString principle="传统原理",path;
        int volume=0;
        bool loop=true;
        int lifetime=0;
        bool destroyOnFinish=false;
        for(auto&s:params.split(';')){
            QString seg=s.trimmed();
            if(seg.startsWith("principle="))principle=seg.mid(10);
            else if(seg.startsWith("path="))path=seg.mid(5);
            else if(seg.startsWith("volume="))volume=seg.mid(7).toInt();
            else if(seg.startsWith("loop="))loop=(seg.mid(5).toLower()=="true");
            else if(seg.startsWith("lifetime="))lifetime=seg.mid(9).toInt();
            else if(seg.startsWith("destroy_on_finish="))destroyOnFinish=(seg.mid(18).toLower()=="true");
        }
        if(path.isEmpty())path=params.trimmed();
        if(path.isEmpty())return;

        // 视频壁纸
        QStringList videoExts={".mp4",".avi",".mov",".mkv",".wmv",".flv",".webm",".m4v"};
        bool isVideo=false;
        for(auto&e:videoExts) if(path.toLower().endsWith(e)){isVideo=true;break;}
        if(isVideo && principle=="mpv原理"){
            QString real=player->findVideo(path);
            if(real.isEmpty()){qWarning()<<"找不到视频:"<<path;return;}
            QString mpv=player->findMpv();
            if(mpv.isEmpty()){qWarning()<<"找不到 mpv.exe";return;}
            // 停旧壁纸
            if(player->mpvWallpaperLifetimeTimer){player->mpvWallpaperLifetimeTimer->stop();player->mpvWallpaperLifetimeTimer->deleteLater();player->mpvWallpaperLifetimeTimer=nullptr;}
            if(player->mpvWallpaperProcess){player->mpvWallpaperProcess->terminate();player->mpvWallpaperProcess->waitForFinished(1000);if(player->mpvWallpaperProcess->state()!=QProcess::NotRunning)player->mpvWallpaperProcess->kill();player->mpvWallpaperProcess->deleteLater();player->mpvWallpaperProcess=nullptr;}
            QStringList args={"--wid=0","--no-border","--no-osc","--no-input-default-bindings",
                "--no-input-cursor",QString("--volume=%1").arg(volume),
                "--hwdec=auto","--really-quiet"};
            if(loop)args.append("--loop=inf");
            args.append(real);
            player->mpvWallpaperProcess=new QProcess(player);
            QObject::connect(player->mpvWallpaperProcess, &QProcess::started, player, [player=player, proc=player->mpvWallpaperProcess]() {
                player->assignProcessToJob(proc->processId());
            });
            player->mpvWallpaperProcess->start(mpv,args);
            if(lifetime>0){
                player->mpvWallpaperLifetimeTimer=new QTimer(player);
                player->mpvWallpaperLifetimeTimer->setSingleShot(true);
                QObject::connect(player->mpvWallpaperLifetimeTimer,&QTimer::timeout,player,[this](){
                    if(player->mpvWallpaperProcess){
                        player->mpvWallpaperProcess->terminate();
                        player->mpvWallpaperProcess->waitForFinished(1000);
                        if(player->mpvWallpaperProcess->state()!=QProcess::NotRunning)
                            player->mpvWallpaperProcess->kill();
                    }
                });
                player->mpvWallpaperLifetimeTimer->start(lifetime);
            }
            if(!loop && destroyOnFinish){
                QTimer*poll=new QTimer(player);
                poll->setInterval(500);
                QPointer<QProcess>ref=player->mpvWallpaperProcess;
                QObject::connect(poll,&QTimer::timeout,player,[poll,ref](){
                    if(!ref||ref->state()==QProcess::NotRunning){poll->stop();poll->deleteLater();}
                });
                poll->start();
            }
            return;
        }
        // 图片壁纸（或非 mpv 原理的视频）
        QString real=player->findImage(path);
        if(real.isEmpty())real=player->findVideo(path);
        if(real.isEmpty()){qWarning()<<"壁纸文件未找到:"<<path;return;}
        QString full=QFileInfo(real).absoluteFilePath();
        SystemParametersInfoW(SPI_SETDESKWALLPAPER,0,(PVOID)full.utf16(),
            SPIF_UPDATEINIFILE|SPIF_SENDWININICHANGE);
    }
    void customCmd(const QString&params){
        QProcess::startDetached("cmd.exe",{"/c",params});
    }
    void closeVideo(const QString&params){
        QString cls;
        for(auto&s:params.split(':')) if(s.startsWith("class="))cls=s.mid(6);
        if(!cls.isEmpty()){
            if(player->namedWindows.contains(cls)){
                auto w=player->namedWindows[cls];
                // 尝试通过 pid 结束
                bool ok=false;
                if(w){
                    QVariant pidV=w->property("_pid");
                    if(pidV.isValid()){
                        QProcess::startDetached("taskkill",{"/F","/PID",pidV.toString()});
                        ok=true;
                    }
                }
                Q_UNUSED(ok);
                player->namedWindows.remove(cls);
            }
            player->videoClasses.remove(cls);
        }
        player->stopVideoPlayer();
    }

    // ---- window_animation ----
    void windowAnim(const QString&params){
        auto m=QRegularExpression("animations=(.+)").match(params);
        if(!m.hasMatch())return;
        QJsonDocument doc=QJsonDocument::fromJson(m.captured(1).toUtf8());
        QJsonArray anims=doc.array();
        if(anims.isEmpty())return;

        // 新格式检测
        auto first=anims[0].toObject();
        if(first.contains("target_type")){
            // 按 (target_code, target_name) 分组
            QHash<QString,QPair<QString,QString>> groups;
            for(const auto&v:anims){
                auto o=v.toObject();
                QString tname=o.value("target_name").toString();
                if(tname.isEmpty())continue;
                QString ttype=o.value("target_type").toString(QString::fromUtf8("窗口编组"));
                QString tcode=o.value("target_code").toString(ttype==QString::fromUtf8("窗口编组")?"group":"class");
                if(tcode=="external"){
                    QString extClass = o.value("external_class").toString();
                    QString extHandle = o.value("external_handle").toString();
                    QString extTitle = o.value("external_title").toString();
                    HWND hwnd = cz::findTargetWindow(extClass, extHandle, extTitle);
                    if(hwnd && IsWindow(hwnd)){
                        quintptr hkey = (quintptr)hwnd;
                        if(player->externalAnims.contains(hkey)){
                            player->externalAnims[hkey]->stop();
                            player->externalAnims[hkey]->deleteLater();
                            player->externalAnims.remove(hkey);
                        }

                        QJsonObject anim = o;
                        int dur = qMax(50, int(cz::jd(anim, "duration", 1000)));
                        QString position = anim.value("position").toString("0,0");
                        QString easing = anim.value("easing").toString("ease_in_out");
                        QString posType = anim.value("position_type").toString("绝对位置");
                        QString moveMode = anim.value("move_mode").toString("相对静止");
                        QString origin = anim.value("origin").toString("screen");
                        bool boundRestrict = anim.value("boundary_restrict").toBool(false);

                        RECT rect;
                        GetWindowRect(hwnd, &rect);
                        int startX = rect.left, startY = rect.top;
                        int W = rect.right - rect.left, H = rect.bottom - rect.top;

                        double tgX = position.section(',', 0, 0).toDouble();
                        double tgY = position.section(',', 1, 1).toDouble();
                        if(posType == "相对位置"){
                            tgX = tgX / 100.0 * cz::screenW();
                            tgY = tgY / 100.0 * cz::screenH();
                        }

                        int finalX = startX, finalY = startY;
                        if(origin == "self"){
                            finalX = startX + int(tgX);
                            finalY = startY + int(tgY);
                        } else if(origin == "target"){
                            QString tCls = anim.value("target_class").toString();
                            QString tHwnd = anim.value("target_handle").toString();
                            QString tTitle = anim.value("target_title").toString();
                            HWND targetH = cz::findTargetWindow(tCls, tHwnd, tTitle);
                            int baseX = 0, baseY = 0;
                            if(targetH && IsWindow(targetH)){
                                RECT tr; GetWindowRect(targetH, &tr);
                                baseX = tr.left; baseY = tr.top;
                            } else if(!tCls.isEmpty() && player->classGeometryCache.contains(tCls)){
                                auto g = player->classGeometryCache[tCls];
                                baseX = g.x; baseY = g.y;
                            }
                            finalX = baseX + int(tgX);
                            finalY = baseY + int(tgY);
                        } else {
                            if(moveMode == "相对静止"){
                                int curCx = startX + W/2;
                                int curCy = startY + H/2;
                                finalX = startX + int(tgX - curCx);
                                finalY = startY + int(tgY - curCy);
                            } else {
                                finalX = int(tgX) - W/2;
                                finalY = int(tgY) - H/2;
                            }
                        }

                        if(boundRestrict){
                            QRect sr = cz::screenGeom();
                            finalX = qBound(0, finalX, qMax(0, sr.width() - W));
                            finalY = qBound(0, finalY, qMax(0, sr.height() - H));
                        }

                        auto elap = new QElapsedTimer();
                        elap->start();
                        auto timer = new QTimer();
                        timer->setInterval(16);
                        player->externalAnims[hkey] = timer;

                        QObject::connect(timer, &QTimer::timeout, [=](){
                            if(!IsWindow(hwnd)){
                                timer->stop(); timer->deleteLater(); delete elap;
                                player->externalAnims.remove(hkey);
                                return;
                            }
                            double t = double(elap->elapsed()) / dur;
                            if(t > 1.0) t = 1.0;
                            double e = cz::ease(t, easing);
                            int nx = int(startX + (finalX - startX) * e);
                            int ny = int(startY + (finalY - startY) * e);
                            SetWindowPos(hwnd, NULL, nx, ny, 0, 0, SWP_NOSIZE|SWP_NOZORDER|SWP_NOACTIVATE);
                            if(t >= 1.0){
                                timer->stop(); timer->deleteLater(); delete elap;
                                player->externalAnims.remove(hkey);
                            }
                        });
                        timer->start();
                    }
                    continue;
                }
                QString k=tcode+":"+tname;
                if(!groups.contains(k))groups.insert(k,{tcode,tname});
            }
            for(auto it=groups.begin();it!=groups.end();++it){
                QString code=it.value().first;
                QString name=it.value().second;
                QJsonArray sub;
                for(const auto&v:anims){
                    auto o=v.toObject();
                    QString tname=o.value("target_name").toString();
                    if(tname!=name)continue;
                    QString ttype=o.value("target_type").toString(QString::fromUtf8("窗口编组"));
                    QString tcode=o.value("target_code").toString(ttype==QString::fromUtf8("窗口编组")?"group":"class");
                    if(tcode!=code)continue;
                    sub.append(v);
                }
                if(sub.isEmpty())continue;
                player->trackRuntime->create(code,name,sub);
            }
            return;
        }
        // 旧格式
        auto tm=QRegularExpression("target=([^:]+):([^:]+)").match(params);
        if(!tm.hasMatch())return;
        QString code=tm.captured(1);
        QString name=tm.captured(2);
        player->trackRuntime->create(code,name,anims);
    }

    // ---- array_transform ----
    void arrayTransform(const QString&params){
        auto m=QRegularExpression("data=(.+)").match(params);
        if(!m.hasMatch())return;
        QJsonDocument doc=QJsonDocument::fromJson(m.captured(1).toUtf8());
        QJsonObject data=doc.object();
        QString g=data.value("group").toString();
        if(g.isEmpty())return;
        int dur=qBound(50,data.value("duration").toInt(300),5000);

        // 继承原始阵列字段
        QString targetKey=data.value("target_array_key").toString();
        if(!targetKey.isEmpty() && targetKey.startsWith("project::")){
            QString arrId=targetKey.mid(9);
            for(const auto&v:player->arrayRuntime->arrays){
                auto a=v.toObject();
                if(a.value("id").toString()==arrId){
                    for(auto&k:{"bound_positions","position","anchor","offset",
                                "radius_x","radius_y","unit","fill","sides"}){
                        if(!data.contains(k) && a.contains(k))
                            data[k]=a.value(k);
                    }
                    break;
                }
            }
        }

        QJsonObject arrDef=data;
        arrDef["type"]=data.value("array_type").toString(data.value("type").toString("直线阵列"));
        arrDef["group"]=g;
        player->arrayRuntime->applyArrayTransform(arrDef,dur);
    }
};

// ============================================================================
// RegularPopup 实现
// ============================================================================
static Qt::WindowFlags buildPopupFlags(const QJsonObject&cze){
    auto ctrl=cze.value("window_control_detail").toObject();
    QString style=ctrl.value("window_style").toString("normal_fixed");
    bool topmost=ctrl.value("topmost").toBool(true);
    bool taskbar=cze.value("show_in_taskbar").toBool(true);
    Qt::WindowFlags flags=Qt::Window;
    if(topmost)flags|=Qt::WindowStaysOnTopHint;
    if(style=="tool_fixed"){
        flags|=Qt::Tool;
        flags|=Qt::WindowCloseButtonHint;
    } else if(style=="borderless"){
        flags|=Qt::FramelessWindowHint;
    } else {
        if(ctrl.value("close").toBool(true))flags|=Qt::WindowCloseButtonHint;
        if(ctrl.value("maximize").toBool(false))flags|=Qt::WindowMaximizeButtonHint;
        if(ctrl.value("minimize").toBool(false))flags|=Qt::WindowMinimizeButtonHint;
    }
    if(!taskbar)flags|=Qt::Tool;
    return flags;
}

RegularPopup::RegularPopup(CzePlayer*p,const QJsonObject&c,const QString&content,
                           const QString&type,int lifeMs,const QString&cl,
                           const QString&grp,const QJsonObject&tr,QWidget*parent)
    :QWidget(parent,buildPopupFlags(c)),
     player(p),cze(c),transition(tr),cls(cl),group(grp){
    auto ctrl=c.value("window_control_detail").toObject();
    auto btns=c.value("window_button_detail").toObject().value("buttons").toArray();
    bool resizable=c.value("resizable").toBool(false);
    bool taskbar=c.value("show_in_taskbar").toBool(true);
    QString style=ctrl.value("window_style").toString("normal_fixed");
    bool window_background=ctrl.value("window_background").toBool(true);
    bool window_material=ctrl.value("window_material").toBool(false);
    double op=cz::jd(c,"window_opacity",100)/100.0;
    targetOpacity=qBound(0.0,op,1.0);
    setProperty("_target_opacity",targetOpacity);

    if(!taskbar)setWindowFlag(Qt::Tool,true);
    if(style=="tool_fixed"||style=="borderless"){
        setWindowFlag(Qt::WindowCloseButtonHint,false);
        setWindowFlag(Qt::WindowMaximizeButtonHint,false);
        setWindowFlag(Qt::WindowMinimizeButtonHint,false);
    } else {
        setWindowFlag(Qt::WindowCloseButtonHint,ctrl.value("close").toBool(true));
        setWindowFlag(Qt::WindowMaximizeButtonHint,ctrl.value("maximize").toBool(false));
        setWindowFlag(Qt::WindowMinimizeButtonHint,ctrl.value("minimize").toBool(false));
        setWindowFlag(Qt::MSWindowsFixedSizeDialogHint,!resizable);
    }

    if(window_material && window_background){
        setAttribute(Qt::WA_TranslucentBackground,true);
        setAttribute(Qt::WA_NoSystemBackground,true);
        _materialApplied=true;
    } else if(!window_background){
        if(style=="borderless"){
            setAttribute(Qt::WA_TranslucentBackground,true);
            setAttribute(Qt::WA_NoSystemBackground,true);
        } else {
            _useColorKey=true;
        }
    }

    QString title=c.value("window_title").toString();
    if(title.trimmed().isEmpty())title="xxdz Itoc";
    setWindowTitle(title);
    _cachedLifeMs=lifeMs;

    // 动态尺寸
    QFont f("Microsoft YaHei",10);
    QFontMetrics fm(f);
    int maxPx=0;
    for(auto&line:content.split('\n')) maxPx=qMax(maxPx,fm.horizontalAdvance(line));
    int textW=qMax(136,maxPx);
    int w=qBound(240,104+textW+20,900);
    int availW=qMax(50,w-(56+16+16+16));
    int lh=fm.height();
    int totalLines=0;
    for(auto&line:content.split('\n')){
        if(line.isEmpty()){totalLines++;continue;}
        int cw=0,ln=1;
        for(QChar ch:line){
            int wch=fm.horizontalAdvance(QString(ch));
            if(cw+wch>availW){ln++;cw=wch;}else cw+=wch;
        }
        totalLines+=ln;
    }
    int h=qBound(170,totalLines*lh+12+12+56,700);

    // 自定义尺寸
    bool customSizeEnabled=c.value("custom_size_enabled").toBool(false);
    int customWidth=c.value("custom_width").toInt(0);
    int customHeight=c.value("custom_height").toInt(0);
    int finalW=w,finalH=h;
    if(customSizeEnabled && customWidth>0 && customHeight>0){
        finalW=customWidth; finalH=customHeight;
    }

    auto*main=new QVBoxLayout(this);
    main->setContentsMargins(0,0,0,0); main->setSpacing(0);

    auto*cf=new QFrame(this);
    cf->setAutoFillBackground(true);
    cf->setBackgroundRole(QPalette::Base);
    auto*cl2=new QHBoxLayout(cf); cl2->setContentsMargins(16,12,16,12); cl2->setSpacing(16);

    auto*icon=new QLabel(cf);
    QString ik="info";
    if(type=="warning")ik="warning";
    else if(type=="error")ik="error";
    else if(type=="question")ik="question";

    QString icon_style = c.value("window_icon").toString("自动");
    if (icon_style == "自动") {
        QString pv = QSysInfo::productVersion();
        if (pv == "11") icon_style = "11";
        else if (pv == "10") icon_style = "10";
        else if (pv == "8.1" || pv == "8" || pv == "7" || pv == "Vista") icon_style = "LogonVista78";
        else if (pv == "XP") icon_style = "XP";
        else icon_style = "0~XP";
    }
    QPixmap customPix = p->get_icon_for_window_type(ik, icon_style);
    if(!customPix.isNull())
        icon->setPixmap(customPix.scaled(48,48,Qt::KeepAspectRatio,Qt::SmoothTransformation));
    else{ icon->setText(QString::fromUtf8("ℹ")); icon->setStyleSheet("font-size:36px;color:#0078D7;"); }
    icon->setFixedSize(56,56);
    cl2->addWidget(icon,0,Qt::AlignTop);

    auto*txt=new QLabel(content,cf);
    txt->setWordWrap(true);
    txt->setStyleSheet("font-size:10pt;font-family:'Microsoft YaHei';color:#333;");
    cl2->addWidget(txt,1);
    main->addWidget(cf);

    // 检查 buttons 数组是否为空，为空则默认添加“确定”
    if(btns.isEmpty()){
        btns.append(QString::fromUtf8("确定"));
    }

    auto*bf=new QFrame(this);
    bf->setAutoFillBackground(true);
    bf->setBackgroundRole(QPalette::Button);
    bf->setFixedHeight(56); // 原生按钮通常需要至少 32+上下边距
    // 底部灰条背景保持原样，但【绝对不要】给按钮加样式表，让 Qt 去画原生的
    bf->setStyleSheet("QFrame { background-color: #f0f0f0; }");
    auto*bl=new QHBoxLayout(bf);
    bl->setContentsMargins(15,10,15,10);
    bl->setSpacing(10);
    bl->addStretch();
    int btnIdx=0;
    for(const auto&v:btns){
        auto*btn=new QPushButton(v.toString(),bf);
        // 用 setMinimumSize 让原生样式自己决定高度，不强加固定宽高
        btn->setMinimumSize(88, 32);
        btn->setSizePolicy(QSizePolicy::Fixed, QSizePolicy::Fixed);
        btn->setAutoDefault(true);
        if(btnIdx==0){btn->setDefault(true);btn->setFocus();}
        connect(btn,&QPushButton::clicked,this,&RegularPopup::closeWindow);
        bl->addWidget(btn);
        btnIdx++;
    }
    // 防止布局把按钮区高度压没
    bf->setMinimumHeight(56);
    bf->setMaximumHeight(56);
    main->addWidget(bf);

    // ===== 关键修复：用 setMinimumSize 替代 setFixedSize，防止 Qt 拒绝绘制内部控件 =====
    adjustSize();
    finalH = qMax(finalH, height() + 4); // 留点余量
    finalW = qMax(finalW, width() + 4);  // 留点余量

    if(!resizable) {
        setMinimumSize(finalW, finalH);
        resize(finalW, finalH);
    } else {
        resize(finalW, finalH);
        setMinimumSize(0, 0);
        setMaximumSize(16777215, 16777215);
    }

    QPoint pos;
    if(cze.contains("window_position"))
        pos=p->calcPosition(cze.value("window_position").toObject(),QSize(finalW,finalH));
    else pos=QPoint((cz::screenW()-finalW)/2,(cz::screenH()-finalH)/2);
    move(pos); targetRect=QRect(pos,QSize(finalW,finalH));

    if(!cls.isEmpty()){ p->registerWindowClass(this,cls); p->namedWindows[cls]=this; }
    if(!grp.isEmpty())p->registerWindowGroup(this,grp);
    p->currentWindows.append(this);

    // ===== 记录链接目标 key，供"累加堆叠"使用 =====
    if(cze.contains("window_position")){
        auto pi=cze.value("window_position").toObject();
        if(pi.value("type").toString()=="link"){
            auto lk=pi.value("link_window").toObject();
            QString targetKey=lk.value("window_class").toString(lk.value("window_name").toString());
            if(!targetKey.isEmpty()) setProperty("_link_target_key",targetKey);
        }
    }

    bool applied=p->transitionManager->applyEnterInitial(this,transition,targetRect,targetOpacity);
    if(!applied){ move(pos); setWindowOpacity(targetOpacity); }

    QTimer::singleShot(0,this,[this,applied](){
        setAttribute(Qt::WA_DontShowOnScreen,false);
        if(!applied)setWindowOpacity(targetOpacity);
        show(); raise(); activateWindow();
    });
}

void RegularPopup::showEvent(QShowEvent*e){
    QWidget::showEvent(e);
    raise(); activateWindow();
    if(_useColorKey && !_colorKeyApplied){
        _colorKeyApplied=true;
        cz::applyColorKey((HWND)winId());
    }
    if(_materialApplied){
        cz::enableAcrylic((HWND)winId());
    }
    if(!lifeTimerStarted){
        lifeTimerStarted=true;
        int life=getLife_helper();
        if(life>0)QTimer::singleShot(life,this,[this](){if(isVisible())closeWindow();});
    }
    if(!transition.isEmpty()&&!animPlaying){
        animPlaying=true;
        auto en=transition.value("enter").toObject();
        if(en.isEmpty())en=transition;
        if(!en.isEmpty()){
            int dur=en.value("duration").toInt(500);
            player->transitionManager->playEnter(this,en,targetRect);
            // 动画结束后重置
            QTimer::singleShot(dur+100,this,[this](){animPlaying=false;});
        }
    }
}

void RegularPopup::closeWindow(){
    if(_isClosing||closing)return;
    _isClosing=true;closing=true;

    // ===== 阵列：释放槽位 =====
    QString arrayGroup=property("_arrayGroupName").toString();
    if(!arrayGroup.isEmpty()){
        player->arrayRuntime->release(QString::number((quintptr)this));
    }

    // ===== 脱壳模式缓存 =====
    if(!cls.isEmpty() && cze.value("window_class_destroy_mode").toString() == "shell"){
        player->classGeometryCache[cls] = {x(), y(), width(), height()};
        qDebug() << "  [脱壳] 已保存类" << cls << "的几何信息:" << x() << y() << width() << height();
    }

    // ===== 停用该类名对应的调整图层 =====
    if(!cls.isEmpty())player->deactivateAdjustLayersForClass(cls);

    if(!cls.isEmpty())player->namedWindows.remove(cls);
    player->removeWindow(this);
    player->currentWindows.removeAll(this);
    if(!transition.isEmpty()&&!animPlaying){
        animPlaying=true;
        auto ex=transition.value("exit").toObject();
        if(ex.isEmpty())ex=transition;
        player->transitionManager->playExit(this,ex,[this](){close();deleteLater();});
        return;
    }
    close();
    deleteLater();
}

void RegularPopup::closeEvent(QCloseEvent*e){
    if(_useColorKey && _colorKeyApplied){
        cz::removeColorKey((HWND)winId());
    }
    if(closing){e->accept();return;}
    e->ignore(); closeWindow();
}

void RegularPopup::mousePressEvent(QMouseEvent*e){
    if(e->button()==Qt::LeftButton){
        int tb=30;
        if(auto*st=style())tb=st->pixelMetric(QStyle::PM_TitleBarHeight);
        if(e->globalPosition().y()>=frameGeometry().top()&&
           e->globalPosition().y()<=frameGeometry().top()+tb){
            dragPos=e->globalPosition().toPoint()-pos(); dragging=true;
        }
    }
}
void RegularPopup::mouseMoveEvent(QMouseEvent*e){
    if(dragging&&(e->buttons()&Qt::LeftButton))
        move(e->globalPosition().toPoint()-dragPos);
}

int RegularPopup::getLife_helper()const{
    return _cachedLifeMs;
}

void RegularPopup::paintEvent(QPaintEvent*e){
    if(_useColorKey){
        QPainter p(this);
        p.fillRect(rect(),QColor(1,2,3));
    }
    QWidget::paintEvent(e);
}

// ============================================================================
// ImagePopup 实现（含镂空/GIF 手动播放/标题栏补偿）
// ============================================================================
static Qt::WindowFlags buildImageFlags(const QJsonObject&cze){
    auto ctrl=cze.value("window_control_detail").toObject();
    QString style=ctrl.value("window_style").toString("normal_fixed");
    bool topmost=ctrl.value("topmost").toBool(true);
    bool taskbar=cze.value("show_in_taskbar").toBool(true);
    Qt::WindowFlags flags=Qt::Window;
    if(topmost)flags|=Qt::WindowStaysOnTopHint;
    if(style=="borderless"){
        flags|=Qt::FramelessWindowHint;
    } else if(style=="tool_fixed"){
        flags|=Qt::Tool;
        flags|=Qt::WindowCloseButtonHint;
    } else {
        if(ctrl.value("close").toBool(true))flags|=Qt::WindowCloseButtonHint;
        if(ctrl.value("maximize").toBool(false))flags|=Qt::WindowMaximizeButtonHint;
        if(ctrl.value("minimize").toBool(false))flags|=Qt::WindowMinimizeButtonHint;
    }
    if(!taskbar)flags|=Qt::Tool;
    return flags;
}

ImagePopup::ImagePopup(CzePlayer*p,const QJsonObject&c,const QString&title,int lifeMs,
                       const QString&cl,const QString&grp,const QPoint&pos,
                       const QJsonObject&tr,QWidget*parent)
    :QWidget(parent,buildImageFlags(c)),
     player(p),cze(c),transition(tr),cls(cl),group(grp){
    auto ctrl=c.value("window_control_detail").toObject();
    bool taskbar=c.value("show_in_taskbar").toBool(true);
    QString styleKey=ctrl.value("window_style").toString("normal_fixed");
    hollowEnabled=c.value("hollow_enabled").toBool(false);
    hollowMode=c.value("hollow_mode").toString("alpha");
    hollowColor=QColor(c.value("hollow_color").toString("#00FF00"));
    double op=cz::jd(c,"window_opacity",100)/100.0;
    targetOpacity=qBound(0.0,op,1.0);
    setProperty("_target_opacity",targetOpacity);

    bool window_background=ctrl.value("window_background").toBool(true);
    bool window_material=ctrl.value("window_material").toBool(false);
    bool is_borderless=(styleKey=="borderless");

    if((hollowEnabled || !window_background) && is_borderless){
        setWindowFlag(Qt::FramelessWindowHint,true);
        setAttribute(Qt::WA_TranslucentBackground,true);
        setAttribute(Qt::WA_NoSystemBackground,true);
        setStyleSheet("background:transparent;");
        if(window_material) _materialApplied=true;
    } else if((hollowEnabled || !window_background) && !is_borderless){
        _useColorKey=true;
    } else if(window_material){
        setAttribute(Qt::WA_TranslucentBackground,true);
        setAttribute(Qt::WA_NoSystemBackground,true);
        _materialApplied=true;
    } else {
        if(!taskbar)setWindowFlag(Qt::Tool,true);
        if(styleKey!="tool_fixed"&&styleKey!="borderless"){
            setWindowFlag(Qt::WindowCloseButtonHint,ctrl.value("close").toBool(true));
            setWindowFlag(Qt::WindowMaximizeButtonHint,ctrl.value("maximize").toBool(false));
            setWindowFlag(Qt::WindowMinimizeButtonHint,ctrl.value("minimize").toBool(false));
        }
    }
    _cachedLifeMs=lifeMs;
    QString t=title;
    if(t.trimmed().isEmpty())t=hollowEnabled?QString():"xxdz Itoc";
    if(!hollowEnabled)setWindowTitle(t);

    auto*lay=new QVBoxLayout(this);
    lay->setContentsMargins(0,0,0,0); lay->setSpacing(0);
    imgLbl=new QLabel(this);
    imgLbl->setAlignment(Qt::AlignCenter);
    if(hollowEnabled)imgLbl->setStyleSheet("background:transparent;");
    lay->addWidget(imgLbl);

    QString real=player->findImage(c.value("image_path").toString());
    if(!real.isEmpty()){
        bool isGif=real.toLower().endsWith(".gif");
        int cw=c.value("custom_width").toInt(0);
        int ch=c.value("custom_height").toInt(0);
        bool csz=c.value("custom_size_enabled").toBool(false);
        int scalePct=c.value("scale_percent").toInt(100);

        if(isGif){
            movie=new QMovie(real,{},this);
            movie->jumpToFrame(0);
            QSize fs=movie->currentPixmap().size();
            int targetW,targetH;
            if(csz&&cw>0&&ch>0){targetW=cw;targetH=ch;}
            else if(scalePct!=100){targetW=int(fs.width()*scalePct/100.0);targetH=int(fs.height()*scalePct/100.0);}
            else {targetW=fs.width();targetH=fs.height();}
            // 限制最大
            if(targetW>1920||targetH>1080){
                double ratio=qMin(1920.0/targetW,1080.0/targetH);
                targetW=int(targetW*ratio);targetH=int(targetH*ratio);
            }
            // 拆帧
            if(targetW!=fs.width()||targetH!=fs.height()){
                int frameCount=movie->frameCount();
                if(frameCount>0){
                    for(int i=0;i<frameCount;i++){
                        movie->jumpToFrame(i);
                        QPixmap pm=movie->currentPixmap();
                        if(pm.isNull())continue;
                        QPixmap sc=pm.scaled(targetW,targetH,Qt::KeepAspectRatio,Qt::SmoothTransformation);
                        gifFrames.append(sc.toImage());
                        int delay=movie->nextFrameDelay();
                        gifDurations.append(delay>0?delay:100);
                    }
                    tw=targetW;th=targetH;
                    imgLbl->setFixedSize(tw,th);
                    setFixedSize(tw,th);
                } else {
                    movie->setScaledSize(QSize(targetW,targetH));
                    imgLbl->setMovie(movie);
                    movie->start();
                    tw=targetW;th=targetH;
                    imgLbl->setFixedSize(tw,th);
                    setFixedSize(tw,th);
                }
            } else {
                movie->setScaledSize(QSize(targetW,targetH));
                imgLbl->setMovie(movie);
                movie->start();
                tw=targetW;th=targetH;
                imgLbl->setFixedSize(tw,th);
                setFixedSize(tw,th);
            }
            // 如果拆帧了，手动起定时器
            if(!gifFrames.isEmpty()){
                startGifTimer();
            }
        } else {
            QPixmap pm;
            if(player->imageCache.contains(real))pm=player->imageCache.value(real);
            else{pm=QPixmap(real);if(!pm.isNull())player->imageCache.insert(real,pm);}
            if(!pm.isNull()){
                QSize fs=pm.size();
                int targetW,targetH;
                if(csz&&cw>0&&ch>0){targetW=cw;targetH=ch;}
                else if(scalePct!=100){targetW=int(fs.width()*scalePct/100.0);targetH=int(fs.height()*scalePct/100.0);}
                else{targetW=fs.width();targetH=fs.height();}
                if(targetW>1920||targetH>1080){
                    double ratio=qMin(1920.0/targetW,1080.0/targetH);
                    targetW=int(targetW*ratio);targetH=int(targetH*ratio);
                }
                QPixmap sc=pm.scaled(targetW,targetH,Qt::KeepAspectRatio,Qt::SmoothTransformation);
                tw=sc.width();th=sc.height();
                if(hollowEnabled)sc=applyHollowToPixmap(sc);
                imgLbl->setPixmap(sc);
                imgLbl->setFixedSize(tw,th);
                setFixedSize(tw,th);
            }
        }
    } else {
        setFixedSize(300,200);
        imgLbl->setText("图片未找到");
    }

    // 标题栏补偿
    QPoint fp=pos;
    if(!hollowEnabled){
        int tb=30;
        if(auto*st=QWidget::style())tb=st->pixelMetric(QStyle::PM_TitleBarHeight);
        if(tb<=0)tb=30;
        fp.setY(fp.y()+tb);
    }
    move(fp); targetRect=QRect(fp,QSize(width(),height()));

    if(!cls.isEmpty()){ player->registerWindowClass(this,cls); player->namedWindows[cls]=this; }
    if(!grp.isEmpty())player->registerWindowGroup(this,grp);
    player->currentWindows.append(this);

    // ===== 记录链接目标 key，供"累加堆叠"使用 =====
    if(cze.contains("window_position")){
        auto pi=cze.value("window_position").toObject();
        if(pi.value("type").toString()=="link"){
            auto lk=pi.value("link_window").toObject();
            QString targetKey=lk.value("window_class").toString(lk.value("window_name").toString());
            if(!targetKey.isEmpty()) setProperty("_link_target_key",targetKey);
        }
    }

    bool applied=player->transitionManager->applyEnterInitial(this,transition,targetRect,targetOpacity);
    if(!applied){ move(fp); setWindowOpacity(targetOpacity); }

    QTimer::singleShot(0,this,[this,applied](){
        setAttribute(Qt::WA_DontShowOnScreen,false);
        if(!applied)setWindowOpacity(targetOpacity);
        show(); raise(); activateWindow();
    });
}

void ImagePopup::startGifTimer(){
    if(gifFrames.isEmpty())return;
    if(gifTimer){gifTimer->stop();gifTimer->deleteLater();}
    gifTimer=new QTimer(this);
    gifIndex=0;
    QPixmap first=QPixmap::fromImage(gifFrames[0]);
    if(hollowEnabled)first=applyHollowToPixmap(first);
    imgLbl->setPixmap(first);
    QObject::connect(gifTimer,&QTimer::timeout,this,[this](){
        if(gifFrames.isEmpty())return;
        gifIndex=(gifIndex+1)%gifFrames.size();
        QPixmap pm=QPixmap::fromImage(gifFrames[gifIndex]);
        if(hollowEnabled)pm=applyHollowToPixmap(pm);
        imgLbl->setPixmap(pm);
        int d=gifIndex<gifDurations.size()?gifDurations[gifIndex]:100;
        if(d<=0)d=100;
        gifTimer->start(d);
    });
    gifTimer->start(gifDurations.isEmpty()?100:gifDurations[0]);
}

QPixmap ImagePopup::applyHollowToPixmap(const QPixmap&pm){
    if(!hollowEnabled)return pm;
    if(hollowMode=="alpha")return pm;
    if(hollowMode=="chroma"){
        QImage img=pm.toImage().convertToFormat(QImage::Format_ARGB32);
        int tr=hollowColor.red(),tg=hollowColor.green(),tb=hollowColor.blue();
        for(int y=0;y<img.height();y++){
            for(int x=0;x<img.width();x++){
                QColor c=img.pixelColor(x,y);
                if(c.red()==tr&&c.green()==tg&&c.blue()==tb){
                    img.setPixelColor(x,y,QColor(tr,tg,tb,0));
                }
            }
        }
        return QPixmap::fromImage(img);
    }
    return pm;
}

void ImagePopup::paintEvent(QPaintEvent*e){
    if(_useColorKey){
        QPainter p(this);
        p.fillRect(rect(),QColor(1,2,3));
    }
    QWidget::paintEvent(e);
}

void ImagePopup::showEvent(QShowEvent*e){
    QWidget::showEvent(e);
    raise(); activateWindow();
    if(_useColorKey && !_colorKeyApplied){
        _colorKeyApplied=true;
        cz::applyColorKey((HWND)winId());
    }
    if(_materialApplied){
        cz::enableAcrylic((HWND)winId());
    }
    if(!lifeTimerStarted){
        lifeTimerStarted=true;
        int lifeMs=_cachedLifeMs;
        if(lifeMs>0)QTimer::singleShot(lifeMs,this,[this](){if(isVisible())closeWindow();});
    }
    if(!transition.isEmpty()&&!animPlaying){
        animPlaying=true;
        auto en=transition.value("enter").toObject();
        if(en.isEmpty())en=transition;
        if(!en.isEmpty()){
            int dur=en.value("duration").toInt(500);
            player->transitionManager->playEnter(this,en,targetRect);
            QTimer::singleShot(dur+100,this,[this](){animPlaying=false;});
        }
    }
}

void ImagePopup::closeWindow(){
    if(_isClosing||closing)return;
    _isClosing=true;closing=true;
    if(gifTimer){gifTimer->stop();gifTimer->deleteLater();gifTimer=nullptr;}
    if(movie)movie->stop();

    // ===== 阵列：释放槽位 =====
    QString arrayGroup=property("_arrayGroupName").toString();
    if(!arrayGroup.isEmpty()){
        player->arrayRuntime->release(QString::number((quintptr)this));
    }

    // ===== 脱壳模式缓存 =====
    if(!cls.isEmpty() && cze.value("window_class_destroy_mode").toString() == "shell"){
        player->classGeometryCache[cls] = {x(), y(), width(), height()};
        qDebug() << "  [脱壳] 已保存类" << cls << "的几何信息:" << x() << y() << width() << height();
    }

    // ===== 停用该类名对应的调整图层 =====
    if(!cls.isEmpty())player->deactivateAdjustLayersForClass(cls);

    if(!cls.isEmpty())player->namedWindows.remove(cls);
    player->removeWindow(this);
    player->currentWindows.removeAll(this);
    if(!transition.isEmpty()&&!animPlaying){
        animPlaying=true;
        auto ex=transition.value("exit").toObject();
        if(ex.isEmpty())ex=transition;
        player->transitionManager->playExit(this,ex,[this](){close();deleteLater();});
        return;
    }
    close();
    deleteLater();
}

void ImagePopup::closeEvent(QCloseEvent*e){
    if(_useColorKey && _colorKeyApplied){
        cz::removeColorKey((HWND)winId());
    }
    if(closing){e->accept();return;}
    e->ignore(); closeWindow();
}
void ImagePopup::mousePressEvent(QMouseEvent*e){
    if(e->button()==Qt::LeftButton){
        dragPos=e->globalPosition().toPoint()-pos(); dragging=true;
    } else if(e->button()==Qt::RightButton){
        closeWindow();
    }
}
void ImagePopup::mouseMoveEvent(QMouseEvent*e){
    if(dragging&&(e->buttons()&Qt::LeftButton))
        move(e->globalPosition().toPoint()-dragPos);
}



// ============================================================================
// CzePlayer 所有方法实现
// ============================================================================
CzePlayer::CzePlayer(){
    setWindowFlags(Qt::Tool|Qt::FramelessWindowHint);
    setAttribute(Qt::WA_TranslucentBackground);
    resize(1,1); move(0,0); setWindowOpacity(0.0); show();

    auto*s=QApplication::primaryScreen();
    if(s){ screenWidth=s->size().width(); screenHeight=s->size().height(); }

    transitionManager=new TransitionManager(this);
    commandExecutor=new CommandExecutor(this);
    arrayRuntime=new ArrayRuntime(this);
    trackRuntime=new AnimationTrackRuntime(this);

    // 初始化 Job Object，设置随主进程退出而自动杀死子进程
    m_job = CreateJobObjectW(nullptr, nullptr);
    if (m_job) {
        JOBOBJECT_EXTENDED_LIMIT_INFORMATION jeli = { 0 };
        jeli.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        SetInformationJobObject(m_job, JobObjectExtendedLimitInformation, &jeli, sizeof(jeli));
    }

    // 按系统版本选图标风格（优先 ico/11，回退 ico/10，再回退 ico）
    QString base=QDir(QCoreApplication::applicationDirPath()).filePath("ico/11");
    if(!QFile::exists(QDir(base).filePath("xinxi.ico"))){
        QString alt=QDir(QCoreApplication::applicationDirPath()).filePath("ico/10");
        if(QFile::exists(QDir(alt).filePath("xinxi.ico"))) base=alt;
    }
    if(!QFile::exists(QDir(base).filePath("xinxi.ico"))){
        QString alt=QDir(QCoreApplication::applicationDirPath()).filePath("ico");
        if(QFile::exists(QDir(alt).filePath("xinxi.ico"))) base=alt;
    }
    struct K{const char*k;const char*f;};
    K ks[]={{"info","xinxi.ico"},{"warning","jinggao.ico"},
            {"error","cuowu.ico"},{"question","xunwen.ico"}};
    for(auto&kv:ks){
        QString p=QDir(base).filePath(kv.f);
        if(QFile::exists(p))iconPixmaps[kv.k]=QPixmap(p);
    }

    // ===== 加载所有风格的图标（11、10、LogonVista78、XP、0~XP） =====
    QString icoBase = QDir(QCoreApplication::applicationDirPath()).filePath("ico");
    if (QDir(icoBase).exists()) {
        QDir icoDir(icoBase);
        for (const QString& styleName : icoDir.entryList(QDir::Dirs | QDir::NoDotAndDotDot)) {
            QString styleDir = QDir(icoBase).filePath(styleName);
            QHash<QString, QPixmap> pixmaps;
            for(auto&kv:ks){
                QString p=QDir(styleDir).filePath(kv.f);
                if(QFile::exists(p)) pixmaps[kv.k]=QPixmap(p);
            }
            if(!pixmaps.isEmpty()) _iconStylePixmaps[styleName] = pixmaps;
        }
    }
}

QPixmap CzePlayer::get_icon_for_window_type(const QString& window_type, const QString& icon_style){
    if (icon_style == "自动" || icon_style.isEmpty()) {
        if (iconPixmaps.contains(window_type)) return iconPixmaps[window_type];
        return QPixmap();
    }
    if (_iconStylePixmaps.contains(icon_style)) {
        if (_iconStylePixmaps[icon_style].contains(window_type)) {
            return _iconStylePixmaps[icon_style][window_type];
        }
    }
    return iconPixmaps.value(window_type, QPixmap());
}

CzePlayer::~CzePlayer(){
    if(watchdogProcess){watchdogProcess->kill();watchdogProcess->waitForFinished(1000);}
    if(audioProcess){audioProcess->terminate();audioProcess->waitForFinished(1000);}
    if(videoProcess){videoProcess->terminate();videoProcess->waitForFinished(1000);}
    if(mpvWallpaperProcess){mpvWallpaperProcess->terminate();mpvWallpaperProcess->waitForFinished(1000);}
}

void CzePlayer::run(){
    // ========== ① 最高优先级：信号文件 ==========
    QString sig=QDir(QCoreApplication::applicationDirPath()).filePath("temp/launch_info.json");
    if(QFile::exists(sig)){
        QFile f(sig);
        if(f.open(QIODevice::ReadOnly)){
            auto doc=QJsonDocument::fromJson(f.readAll()).object();
            f.close(); QFile::remove(sig);
            QString target=doc.value("filePath").toString();
            if(QFile::exists(target)){
                QFile tf(target);
                if(tf.open(QIODevice::ReadOnly)){
                    loadFromDict(QJsonDocument::fromJson(tf.readAll()).object());
                    startPlay(); return;
                }
            }
        }
    }

    // ========== ② 次优先级：占位符 CZEDATA_CONTENT ==========
    if(!czedataContent.isEmpty()){
        auto doc=QJsonDocument::fromJson(czedataContent.toUtf8());
        if(!doc.isNull() && doc.isObject()){
            qDebug()<<"[加载优先级] 使用嵌入的 CZEDATA_CONTENT 数据";
            loadFromDict(doc.object());
            startPlay();
            return;
        } else {
            qWarning()<<"[加载优先级] CZEDATA_CONTENT 解析失败，回退到文件";
        }
    }

    // ========== ③ 兜底：磁盘文件或命令行参数 ==========
    QString file;
    QStringList args = QCoreApplication::arguments();
    // 如果命令行带了参数（比如拖拽文件到exe上），优先用命令行参数
    if (args.size() > 1) {
        file = args[1];
        qDebug()<<"[加载优先级] 使用命令行传入的文件:"<<file;
    } else {
        file = QDir(QCoreApplication::applicationDirPath()).filePath("runcze.CzeData");
        if(!QFile::exists(file)) file = "runcze.CzeData";
        qDebug()<<"[加载优先级] 使用默认本地文件:"<<file;
    }

    QFile f(file);
    if(!f.open(QIODevice::ReadOnly)){ qWarning()<<"无法加载 .CzeData"; return; }
    loadFromDict(QJsonDocument::fromJson(f.readAll()).object());
    startPlay();
}

void CzePlayer::loadFromDict(const QJsonObject&d){
    notes=d.value("notes").toArray();
    globalCommands=d.value("global_commands").toArray();
    adjustLayers=d.value("adjust_layers").toArray();
    classDataProject=d.value("class_data_project").toObject();
    metadata=d.value("metadata").toObject();
    arrayRuntime->load(d.value("arrays").toArray());
    if(d.contains("global_random_seed") && !d.value("global_random_seed").isNull()){
        int seed=d.value("global_random_seed").toInt();
        QRandomGenerator::global()->seed(seed);
        qDebug()<<"[随机种子] 已应用:"<<seed;
    }
    if(!metadata.isEmpty()){
        qDebug()<<"[作品信息] 作品名称:"<<metadata.value("work_name").toString();
        qDebug()<<"[作品信息] 作者:"<<metadata.value("author").toString();
        qDebug()<<"[作品信息] 制作时间:"<<metadata.value("created_time").toString();
    }
    qDebug()<<"加载:"<<notes.size()<<"音符,"<<globalCommands.size()<<"命令,"
            <<adjustLayers.size()<<"调整图层,"<<arrayRuntime->arrays.size()<<"阵列,"
            <<classDataProject.size()<<"模类数据";
}

void CzePlayer::startPlay(){
    startWatchdog();
    // ==================== 深度预热开始 ====================
    qDebug() << "[预热] 开始深度预热...";

    // 1. 基础字体与控件预热
    {
        QFont f("Microsoft YaHei", 10);
        QFontMetrics fm(f);
        (void)fm.horizontalAdvance(QStringLiteral("预热中..."));

        QWidget warmup;
        warmup.setWindowFlags(Qt::Tool);
        warmup.setAttribute(Qt::WA_DontShowOnScreen);
        auto* lay = new QVBoxLayout(&warmup);
        auto* btn = new QPushButton(QStringLiteral("确定"), &warmup);
        auto* edit = new QLineEdit(&warmup);
        auto* tab = new QTabWidget(&warmup);
        tab->addTab(new QWidget(), "test");

        lay->addWidget(btn); lay->addWidget(edit); lay->addWidget(tab);

        warmup.show();
        QApplication::processEvents();
        warmup.hide();
    }

    // 2. 模类框彻底预创建（关键！）
    qDebug() << "[预热] 开始预创建所有模类框并填入对象池...";
    for(auto it = classDataProject.begin(); it != classDataProject.end(); ++it){
        auto classData = it.value().toObject();
        QString dispName = classData.value("_original_filename").toString();
        if(dispName.isEmpty()) dispName = it.key().section('_', 0, 0);
        if(dispName.isEmpty()) continue;

        // 生成 2 个实例放入池子，防止短时间内叠加弹出
        for(int i=0; i<2; i++){
            QWidget* w = buildClassWidget(classData, dispName);
            w->move(-9999, -9999);
            w->setAttribute(Qt::WA_DontShowOnScreen);
            w->show();
            QApplication::processEvents(); // 强制 Qt 引擎完成底层渲染、布局和材质生成
            w->hide();
            w->setAttribute(Qt::WA_DontShowOnScreen, false);

            classWidgetPool[dispName].append(w);
        }
        qDebug() << "  [预热] 模类" << dispName << "已预创建 2 个实例";
    }
    qDebug() << "[预热] 模类框预创建完成";

    // 3. 预加载图片
    qDebug() << "[预热] 开始预加载图片...";
    for(const auto&v : notes){
        auto c = v.toObject().value("cze_makers").toObject();
        if(c.value("window_type").toString() != "image") continue;
        QString raw = c.value("image_path").toString();
        QString p = findImage(raw);
        if(p.isEmpty()) continue;
        if(p.toLower().endsWith(".gif")) continue;
        if(imageCache.contains(p)) continue;
        QPixmap pm(p);
        if(!pm.isNull()){
            imageCache.insert(p, pm);
            qDebug() << "  [预热] 图片已缓存:" << p;
        }
    }
    qDebug() << "[预热] 图片预加载完成";

    // 4. 收集音频
    QStringList cs = {"Audio.mp3","audio.mp3","Audio.wav","audio.wav","Audio.flac","Audio.m4a","Audio.ogg"};
    for(auto&n : cs){
        QString p = QDir(QCoreApplication::applicationDirPath()).filePath(n);
        if(QFile::exists(p)){ audioFilePath = p; break; }
    }

    // ==================== 彻底冲刷事件并延迟启动 ====================
    qDebug() << "[预热] 集中预热完成，强制 Qt 引擎刷新...";
    for(int i = 0; i < 10; i++){
        QApplication::processEvents(QEventLoop::AllEvents);
        QThread::msleep(20);
    }

    qDebug() << "[预热] 彻底完成！准备开始播放...";

    // ==================== 延迟启动 ====================
    // 再延迟 500ms，确保用户肉眼能看到界面已就绪，且所有延迟销毁的窗口彻底被系统回收
    QTimer::singleShot(500, this, [this](){
        startMs = QDateTime::currentMSecsSinceEpoch();
        startAudio();
        startAdjustLayerTimer();
        play();
    });
}

void CzePlayer::assignProcessToJob(qint64 pid) {
    if (!m_job) return;
    HANDLE hProc = OpenProcess(PROCESS_SET_QUOTA | PROCESS_TERMINATE, FALSE, (DWORD)pid);
    if (hProc) {
        AssignProcessToJobObject(m_job, hProc);
        CloseHandle(hProc);
    }
}

void CzePlayer::startWatchdog(){
    if (watchdogProcess) return;
    QString mutexName = QString("CzePlayer_Itoc_Watchdog_Mutex_%1").arg(QCoreApplication::applicationPid());
    // 创建互斥体，进程退出时由系统自动销毁
    CreateMutexW(nullptr, FALSE, (LPCWSTR)mutexName.utf16());

    QStringList args;
    args << "--itoc-watchdog" << mutexName << QString::number(QCoreApplication::applicationPid());

    watchdogProcess = new QProcess(this);
    watchdogProcess->start(QCoreApplication::applicationFilePath(), args);
    qDebug() << "[看门狗] 已启动监控进程, PID:" << watchdogProcess->processId();
}

void CzePlayer::startAudio(){
    if(audioFilePath.isEmpty())return;
    QString mpv=findMpv();
    if(mpv.isEmpty())return;
    audioProcess=new QProcess(this);
    QString pipeName=QString("itoc_audio_%1_%2")
        .arg(QCoreApplication::applicationPid())
        .arg(QRandomGenerator::global()->bounded(1000,9999));
    QString ipcArg="\\\\.\\pipe\\"+pipeName;
    QStringList args={"--no-video","--no-osc","--no-input-default-bindings",
        "--no-input-cursor","--cursor-autohide=no","--audio-display=no",
        "--volume=100","--input-ipc-server="+ipcArg,"--msg-level=all=info",
        audioFilePath};
    QObject::connect(audioProcess, &QProcess::started, this, [this, proc = audioProcess]() {
        assignProcessToJob(proc->processId());
    });
    audioProcess->start(mpv,args);
}

void CzePlayer::play(){
    struct Ev{qint64 t;bool isCmd;QJsonObject note;QString cmd;};
    QList<Ev> events;
    for(const auto&v:notes){
        QJsonObject n=v.toObject();
        if(!n.contains("cze_makers"))continue;
        if(n.value("disabled").toBool(false))continue;
        double s=cz::jd(n,"start_s",0);
        events.append({qint64(s*1000),false,n,""});
    }
    for(const auto&v:globalCommands){
        auto c=v.toObject();
        if(c.value("disabled").toBool(false))continue;
        double s=cz::jd(c,"time_s",0);
        events.append({qint64(s*1000),true,{},c.value("command").toString()});
    }
    std::sort(events.begin(),events.end(),
              [](const Ev&a,const Ev&b){ return a.t<b.t; });

    qint64 start=QDateTime::currentMSecsSinceEpoch();
    auto*th=QThread::create([this,events,start](){
        for(const auto&e:events){
            if(!running)return;
            qint64 now=QDateTime::currentMSecsSinceEpoch()-start;
            qint64 slp=e.t-now;
            if(slp>0)QThread::msleep((unsigned long)slp);
            if(!running)return;
            if(e.isCmd){
                QString c=e.cmd;
                QMetaObject::invokeMethod(this,[this,c](){
                    commandExecutor->executeCommand(c);
                },Qt::QueuedConnection);
            } else {
                QJsonObject n=e.note;
                QMetaObject::invokeMethod(this,[this,n](){
                    createWindowNow(n);
                },Qt::QueuedConnection);
            }
        }
    });
    th->start();
    QObject::connect(th,&QThread::finished,th,&QThread::deleteLater);
}

int CzePlayer::getLife(const QJsonObject&note)const{
    auto c=note.value("cze_makers").toObject();
    auto wl=c.value("window_life").toObject();
    if(!wl.value("enabled").toBool())return 0;
    if(wl.value("use_note_duration").toBool())
        return int(note.value("duration_s").toDouble()*1000);
    double v=cz::jd(wl,"value",1000);
    QString u=wl.value("unit").toString("ms");
    if(u=="s")return int(v*1000);
    if(u=="min")return int(v*60000);
    return int(v);
}

void CzePlayer::createWindowNow(const QJsonObject&note){
    if(preventNewWindows)return;
    auto cze=note.value("cze_makers").toObject();
    QString type=cze.value("window_type").toString("info");
    QString cls=cze.value("window_class").toString();
    QString grp=cze.value("window_group").toString();
    QString title=cze.value("window_title").toString();
    int life=getLife(note);

    // ===== 镜像克隆编组 =====
    if(!note.value("__is_clone").toBool() && !grp.isEmpty() && mirrorCloneMap.contains(grp)){
        for(const QString& tgtGrp : mirrorCloneMap[grp]){
            QJsonObject cloneNote = note;
            QJsonObject cloneCze = cze;
            cloneCze["window_group"] = tgtGrp;
            QString oldCls = cloneCze["window_class"].toString();
            if(!oldCls.isEmpty()){
                cloneCze["window_class"] = oldCls + "@clone_" + tgtGrp;
            }
            cloneNote["cze_makers"] = cloneCze;
            cloneNote["__is_clone"] = true;
            QTimer::singleShot(0, this, [this, cloneNote, tgtGrp, oldCls](){
                this->createWindowNow(cloneNote);
                // 克隆体同时也需要与源组共用轨道
                if(!oldCls.isEmpty()){
                    trackRuntime->subscribe(namedWindows.value(cloneNote.value("cze_makers").toObject().value("window_class").toString()),
                                            "class", oldCls, 0, 0, 0, 0);
                }
            });
        }
    }

    playSound(type,cze.value("window_sound").toString("default"));

    // notice
    if(type=="notice"){
        int timeoutMs=life>0?life:5000;
        QString noticeTitle = cze.value("notice_title").toString();
        if (noticeTitle.isEmpty()) noticeTitle = title;
        showNotice(noticeTitle,cze.value("notice_content").toString(),timeoutMs);
        return;
    }

    // 调整图层按类名激活
    if(!cls.isEmpty() && !adjustLayers.isEmpty()){
        activateAdjustLayersForClass(cls);
    }

    // 阵列分配
    bool hasArr=false; QPoint arrPos;
    if(arrayRuntime->captured(grp)){
        auto pid=QString("__pending_%1").arg((quintptr)&note);
        auto p=arrayRuntime->allocate(grp,pid);
        if(p){hasArr=true;arrPos=*p;}
    }

    QJsonObject tr=note.value("transition").toObject();

    if(type=="video"){
        std::optional<QPoint> slot;
        if(hasArr) slot = arrPos;

        if(!grp.isEmpty() || !cls.isEmpty()){
            AnimationTrack* track = nullptr;
            if(!grp.isEmpty()) track = trackRuntime->find("group", grp);
            if(!track && !cls.isEmpty()) track = trackRuntime->find("class", cls);
            if(track){
                QPoint vp;
                if(cze.contains("window_position"))
                    vp=calcPosition(cze.value("window_position").toObject(),QSize(800,600));
                else vp=QPoint((screenWidth-800)/2,(screenHeight-600)/2);

                vp = track->peekPosition(vp.x(), vp.y(), 800, 600);
                slot = vp;
                qDebug() << "  [动画轨道] 视频创建时预对齐到:" << vp;
            }
        }

        QWidget* vw = createVideo(cze,life,cls,grp,slot);
        if(vw){
            bool subscribed=false;
            if(!grp.isEmpty())
                subscribed=trackRuntime->subscribe(vw,"group",grp,
                    vw->x(),vw->y(),vw->width(),vw->height());
            if(!subscribed && !cls.isEmpty())
                subscribed=trackRuntime->subscribe(vw,"class",cls,
                    vw->x(),vw->y(),vw->width(),vw->height());
            if(!cls.isEmpty()){
                QTimer::singleShot(0,this,[this,vw,cls](){
                    bindAdjustLayerCleanup(vw,cls);
                });
            }
        }
        if(hasArr && vw){
            QString oldPid=QString("__pending_%1").arg((quintptr)&note);
            if(arrayRuntime->popMap.contains(oldPid)){
                auto gp=arrayRuntime->popMap.take(oldPid);
                QString newPid=QString::number((quintptr)vw);
                auto slotIt=arrayRuntime->slotList.find(gp.first);
                if(slotIt!=arrayRuntime->slotList.end() && gp.second<slotIt->size()
                   && slotIt->at(gp.second)==oldPid){
                    (*slotIt)[gp.second]=newPid;
                }
                arrayRuntime->popMap[newPid]=gp;
            }
            vw->setProperty("_arrayGroupName",grp);
            vw->setProperty("_arraySlotIndex",arrayRuntime->popMap.value(
                QString::number((quintptr)vw)).second);
        }
        return;
    }
    if(type=="class"||type==QString::fromUtf8("模类框")||type=="UIclass"){
        std::optional<QPoint> slot;
        if(hasArr) slot = arrPos;
        QWidget* cw = createClassPopup(cze, life, cls, grp, tr, slot);
        if(cw){
            bool subscribed=false;
            if(!grp.isEmpty())
                subscribed=trackRuntime->subscribe(cw,"group",grp,
                    cw->x(),cw->y(),cw->width(),cw->height());
            if(!subscribed && !cls.isEmpty())
                subscribed=trackRuntime->subscribe(cw,"class",cls,
                    cw->x(),cw->y(),cw->width(),cw->height());
            if(!cls.isEmpty()){
                QTimer::singleShot(0,this,[this,cw,cls](){
                    bindAdjustLayerCleanup(cw,cls);
                });
            }
        }
        if(hasArr && cw){
            QString oldPid=QString("__pending_%1").arg((quintptr)&note);
            if(arrayRuntime->popMap.contains(oldPid)){
                auto gp=arrayRuntime->popMap.take(oldPid);
                QString newPid=QString::number((quintptr)cw);
                auto slotIt=arrayRuntime->slotList.find(gp.first);
                if(slotIt!=arrayRuntime->slotList.end() && gp.second<slotIt->size()
                   && slotIt->at(gp.second)==oldPid){
                    (*slotIt)[gp.second]=newPid;
                }
                arrayRuntime->popMap[newPid]=gp;
            }
            cw->setProperty("_arrayGroupName",grp);
            cw->setProperty("_arraySlotIndex",arrayRuntime->popMap.value(
                QString::number((quintptr)cw)).second);
        }
        return;
    }

    QPoint pos;
    if(hasArr) pos=arrPos;
    else if(cze.contains("window_position"))
        pos=calcPosition(cze.value("window_position").toObject(),QSize(350,100));
    else pos=QPoint((screenWidth-350)/2,(screenHeight-100)/2);

    // ===== 动画轨道预对齐：窗口出现时直接定位到轨道的当前进度 =====
    if(!grp.isEmpty() || !cls.isEmpty()){
        AnimationTrack* track = nullptr;
        if(!grp.isEmpty()) track = trackRuntime->find("group", grp);
        if(!track && !cls.isEmpty()) track = trackRuntime->find("class", cls);
        if(track){
            int ew = 350, eh = 100;
            if(type=="image"){
                ew = cze.value("custom_width").toInt(350);
                eh = cze.value("custom_height").toInt(100);
            }
            pos = track->peekPosition(pos.x(), pos.y(), ew, eh);
            qDebug() << "  [动画轨道] 窗口创建时预对齐到:" << pos;
        }
    }

    QWidget*w=nullptr;
    if(type=="image"){
        w=new ImagePopup(this,cze,title,life,cls,grp,pos,tr);
    } else {
        w=new RegularPopup(this,cze,cze.value("window_content").toString(),
                           type,life,cls,grp,tr);
    }

    // 回填阵列槽位
    if(hasArr && w){
        int W=w->width(),H=w->height();
        int rx=arrPos.x()-W/2, ry=arrPos.y()-H/2;
        int tb=0;
        if(!w->property("_videoHwnd").isValid() && !w->property("hollow_enabled").toBool()){
            if(auto*st=w->style())tb=st->pixelMetric(QStyle::PM_TitleBarHeight);
            if(tb<=0)tb=30;
        }
        cz::moveWidget(w,rx,ry+tb);
        w->setProperty("_arrayGroupName",grp);
        w->setProperty("_arraySlotIndex",arrayRuntime->popMap.value(
            QString("__pending_%1").arg((quintptr)&note)).second);
        // 重新登记 slot 到真实窗口 id
        QString oldPid=QString("__pending_%1").arg((quintptr)&note);
        if(arrayRuntime->popMap.contains(oldPid)){
            auto gp=arrayRuntime->popMap.take(oldPid);
            QString newPid=QString::number((quintptr)w);
            auto slotIt=arrayRuntime->slotList.find(gp.first);
            if(slotIt!=arrayRuntime->slotList.end() && gp.second<slotIt->size()
               && slotIt->at(gp.second)==oldPid){
                (*slotIt)[gp.second]=newPid;
            }
            arrayRuntime->popMap[newPid]=gp;
        }
    }

    // 订阅动画轨道
    if(w){
        bool subscribed=false;
        if(!grp.isEmpty())
            subscribed=trackRuntime->subscribe(w,"group",grp,
                w->x(),w->y(),w->width(),w->height());
        if(!subscribed && !cls.isEmpty())
            subscribed=trackRuntime->subscribe(w,"class",cls,
                w->x(),w->y(),w->width(),w->height());
    }

    // 绑定调整图层清理
    if(!cls.isEmpty() && w){
        QTimer::singleShot(0,this,[this,w,cls](){
            bindAdjustLayerCleanup(w,cls);
        });
    }
}

QPoint CzePlayer::calcPosition(const QJsonObject&pi,QSize sz){
    QString t=pi.value("type").toString();
    int w=sz.width()>0?sz.width():350;
    int h=sz.height()>0?sz.height():100;
    if(t=="screen"){
        auto sc=pi.value("screen_coords").toObject();
        if(sc.value("coord_type").toString("abs")=="abs")
            return QPoint(cz::ji(sc,"x_abs"),cz::ji(sc,"y_abs"));
        return QPoint(int(screenWidth*cz::jd(sc,"x_rel",0)/100),
                      int(screenHeight*cz::jd(sc,"y_rel",0)/100));
    }
    if(t=="align"){
        auto ac=pi.value("align_coords").toObject();
        QString d=ac.value("direction").toString(QString::fromUtf8("↖"));
        int ox=int(cz::jd(ac,"x_abs",cz::jd(ac,"x_rel",0)));
        int oy=int(cz::jd(ac,"y_abs",cz::jd(ac,"y_rel",0)));
        static QHash<QString,QPair<int,int>> DM={
            {QString::fromUtf8("↖"),{0,0}},{QString::fromUtf8("←"),{0,1}},
            {QString::fromUtf8("↙"),{0,2}},{QString::fromUtf8("↑"),{1,0}},
            {QString::fromUtf8("•"),{1,1}},{QString::fromUtf8("→"),{2,1}},
            {QString::fromUtf8("↗"),{2,0}},{QString::fromUtf8("↓"),{1,2}},
            {QString::fromUtf8("↘"),{2,2}}};
        auto f=DM.value(d,{0,0});
        int x=f.first==0?ox:f.first==1?(screenWidth-w)/2+ox:screenWidth-w-ox;
        int y=f.second==0?oy:f.second==1?(screenHeight-h)/2+oy:screenHeight-h-oy;
        return QPoint(qBound(0,x,qMax(0,screenWidth-w)),
                      qBound(0,y,qMax(0,screenHeight-h)));
    }
    if(t=="random"){
        return QPoint(QRandomGenerator::global()->bounded(qMax(1,screenWidth-w)),
                      QRandomGenerator::global()->bounded(qMax(1,screenHeight-h)));
    }
    if(t=="link"){
        auto lk=pi.value("link_window").toObject();
        QString key=lk.value("window_class").toString(lk.value("window_name").toString());
        if(key.isEmpty()) return QPoint(screenWidth/2-200,screenHeight/2-70);

        QString direction=lk.value("direction").toString(QString::fromUtf8("↘"));
        int offX=40, offY=40;
        if(lk.value("link_type").toString("sys")!="sys"){
            double val=lk.value("add_value").toString("20").toDouble();
            if(lk.value("add_unit").toString("px")=="%"){
                offX=int(screenWidth*val/100.0); offY=int(screenHeight*val/100.0);
            } else {
                offX=offY=int(val);
            }
        }

        int mx=1,my=1;
        if(direction==QString::fromUtf8("↖")){mx=-1;my=-1;}
        else if(direction==QString::fromUtf8("←")){mx=-1;my=0;}
        else if(direction==QString::fromUtf8("↙")){mx=-1;my=1;}
        else if(direction==QString::fromUtf8("↑")){mx=0;my=-1;}
        else if(direction==QString::fromUtf8("→")){mx=1;my=0;}
        else if(direction==QString::fromUtf8("↗")){mx=1;my=-1;}
        else if(direction==QString::fromUtf8("↓")){mx=0;my=1;}
        else if(direction==QString::fromUtf8("•")){mx=0;my=0;}

        // ===== 核心：查找"最后一个链接到同一 target 的可见窗口"作为累加基准 =====
        QWidget* lastLinkedWin=nullptr;
        for(auto it=currentWindows.begin();it!=currentWindows.end();++it){
            QWidget* w=*it;
            if(!w)continue;
            if(w->property("_link_target_key").toString()==key && w->isVisible()){
                lastLinkedWin=w;
            }
        }

        QPoint base;
        int w=sz.width(),h=sz.height();

        if(lastLinkedWin){
            // 情况1：有前序链接窗口 → 基于它累加
            base=lastLinkedWin->pos();
            w=lastLinkedWin->width();
            h=lastLinkedWin->height();
        } else if(namedWindows.contains(key) && namedWindows[key]){
            // 情况2：没有前序链接，但有目标窗口 → 基于目标窗口偏移（第一次链接）
            base=namedWindows[key]->pos();
            w=namedWindows[key]->width();
            h=namedWindows[key]->height();
        } else if(classGeometryCache.contains(key)){
            // 情况3：目标窗口已关闭，基于脱壳缓存
            auto g=classGeometryCache[key];
            base=QPoint(g.x,g.y);
            w=g.w; h=g.h;
        } else {
            // 情况4：目标窗口不存在 → 屏幕中央
            return QPoint(screenWidth/2-200,screenHeight/2-70);
        }

        int x=base.x()+offX*mx;
        int y=base.y()+offY*my;
        x=qBound(0,x,qMax(0,screenWidth-w));
        y=qBound(0,y,qMax(0,screenHeight-h));
        return QPoint(x,y);
    }
    return QPoint((screenWidth-w)/2,(screenHeight-h)/2);
}

void CzePlayer::playSound(const QString&type,const QString&custom){
    if(custom=="none")return;
    QString key=type;
    if(!custom.isEmpty()&&custom!="default")key=custom;
    static const QHash<QString,QString> aliasMap={
        {"info","SystemAsterisk"},{"warning","SystemExclamation"},
        {"error","SystemHand"},{"question","SystemQuestion"},
        {"image","SystemAsterisk"},{"notice","SystemNotification"}};
    QString alias=aliasMap.value(key,"SystemAsterisk");
    if(!PlaySoundW((LPCWSTR)alias.utf16(),nullptr,SND_ALIAS|SND_ASYNC)){
        UINT beep=MB_ICONASTERISK;
        if(key=="warning")beep=MB_ICONEXCLAMATION;
        else if(key=="error")beep=MB_ICONHAND;
        else if(key=="question")beep=MB_ICONQUESTION;
        MessageBeep(beep);
    }
}

QString CzePlayer::findImage(const QString&p)const{
    if(QFile::exists(p))return p;
    QString n=QFileInfo(p).fileName();
    QString app=QCoreApplication::applicationDirPath();
    QStringList ts={QDir(app).filePath("img/"+n),QDir(app).filePath(n),
                    QDir::current().filePath("img/"+n),QDir::current().filePath(n)};
    for(auto&t:ts) if(QFile::exists(t))return t;
    return {};
}

QString CzePlayer::findVideo(const QString&p)const{
    if(QFile::exists(p))return p;
    QString n=QFileInfo(p).fileName();
    QString app=QCoreApplication::applicationDirPath();
    QStringList ts={QDir(app).filePath("video/"+n),QDir(app).filePath(n),
                    QDir::current().filePath("video/"+n),QDir::current().filePath(n)};
    for(auto&t:ts) if(QFile::exists(t))return t;
    return {};
}

QString CzePlayer::findMpv()const{
    QString app=QCoreApplication::applicationDirPath();
    QStringList ts={QDir(app).filePath("mpv.exe"),QDir(app).filePath("mpv.com")};
    for(auto&t:ts) if(QFile::exists(t))return t;

    QDir d(app);
    QStringList subs = d.entryList(QDir::Dirs|QDir::NoDotAndDotDot);
    QString pref64, pref32, fallback;
    bool is64 = (sizeof(void*) == 8);
    for (const QString& sub : subs) {
        QString e=QDir(app).filePath(sub+"/mpv.exe");
        if(!QFile::exists(e)) {
            e=QDir(app).filePath(sub+"/mpv.com");
            if(!QFile::exists(e)) continue;
        }
        QString low = sub.toLower();
        bool isSub64 = low.contains("x86_64") || low.contains("amd64") || low.contains("64");
        bool isSub32 = low.contains("x86") || low.contains("i686") || low.contains("32");

        if (isSub64 && !isSub32) pref64 = e;
        else if (isSub32 && !isSub64) pref32 = e;
        else { if (fallback.isEmpty()) fallback = e; }
    }

    if (is64 && !pref64.isEmpty()) return pref64;
    if (!is64 && !pref32.isEmpty()) return pref32;
    if (!pref64.isEmpty()) return pref64;
    if (!pref32.isEmpty()) return pref32;
    return fallback;
}

QWidget* CzePlayer::createVideo(const QJsonObject&cze,int life,const QString&cls,const QString&grp,
                                const std::optional<QPoint>&arraySlot){
    QString path=findVideo(cze.value("video_path").toString());
    if(path.isEmpty()){qWarning()<<"[视频] 文件未找到:"<<cze.value("video_path").toString();return nullptr;}
    QString mpv=findMpv();
    if(mpv.isEmpty()){qWarning()<<"[视频] 找不到 mpv.exe";return nullptr;}

    // ===== 窗口配置 =====
    QJsonObject ctrl=cze.value("window_control_detail").toObject();
    bool showInTaskbar=cze.value("show_in_taskbar").toBool(true);
    bool resizable=cze.value("resizable").toBool(false);
    double opacity=qBound(0.0,cz::jd(cze,"window_opacity",100)/100.0,1.0);
    bool topmost=ctrl.value("topmost").toBool(true);
    QString windowStyle=ctrl.value("window_style").toString("normal_fixed");

    // ===== 尺寸 =====
    bool customEnabled=cze.value("custom_size_enabled").toBool(false);
    int customW=cze.value("custom_width").toInt(0);
    int customH=cze.value("custom_height").toInt(0);
    int winW=800,winH=600;
    if(customEnabled && customW>0 && customH>0){winW=customW;winH=customH;}

    // ===== 位置 =====
    QPoint pos;
    if(arraySlot){
        pos=QPoint(int(arraySlot->x()-winW/2.0),int(arraySlot->y()-winH/2.0));
    } else if(cze.contains("window_position")){
        pos=calcPosition(cze.value("window_position").toObject(),QSize(winW,winH));
    } else {
        pos=QPoint((screenWidth-winW)/2,(screenHeight-winH)/2);
    }

    // ===== 视频创建前预对齐轨道 =====
    if(!grp.isEmpty() || !cls.isEmpty()){
        AnimationTrack* track = nullptr;
        if(!grp.isEmpty()) track = trackRuntime->find("group", grp);
        if(!track && !cls.isEmpty()) track = trackRuntime->find("class", cls);
        if(track) {
            pos = track->peekPosition(pos.x(), pos.y(), winW, winH);
            qDebug() << "  [视频] 创建时预对齐到:" << pos;
        }
    }

    // ===== 链接堆叠 key =====
    QString linkTargetKey;
    if(cze.contains("window_position")){
        auto pi=cze.value("window_position").toObject();
        if(pi.value("type").toString()=="link"){
            auto lk=pi.value("link_window").toObject();
            linkTargetKey=lk.value("window_class").toString(lk.value("window_name").toString());
        }
    }

    // ===== 音量 =====
    int vol=qBound(0,cze.value("video_volume").toInt(100),100);
    if(cze.value("video_muted").toBool())vol=0;

    // ===== mpv 参数 =====
    QString geom=QString("%1x%2+%3+%4").arg(winW).arg(winH).arg(pos.x()).arg(pos.y());
    QString title=cze.value("window_title").toString("视频");
    if(title.trimmed().isEmpty())title="视频";

    QString pipeName=QString("itoc_video_%1_%2_%3")
        .arg(QCoreApplication::applicationPid())
        .arg(QRandomGenerator::global()->bounded(1000,9999))
        .arg(QDateTime::currentMSecsSinceEpoch()%100000);

    QString ontopArg=topmost?"--ontop":"--no-ontop";
    QString borderArg=(windowStyle=="borderless")?"--no-border":"--border";

    QStringList args={"--force-window=yes","--keep-open=yes","--no-osc",
                      "--no-input-default-bindings","--no-input-cursor",
                      "--cursor-autohide=no","--hwdec=auto","--loop=inf",
                      "--no-keepaspect-window","--gpu-api=opengl","--gpu-context=win",
                      ontopArg, borderArg,
                      QString("--volume=%1").arg(vol),
                      QString("--title=%1").arg(title),
                      QString("--geometry=%1").arg(geom),
                      "--input-ipc-server=\\\\.\\pipe\\"+pipeName,
                      path};

    // ===== 启动进程 =====
    QProcess*proc=new QProcess(this);
    proc->start(mpv,args);
    if(!proc->waitForStarted(3000)){
        qWarning()<<"[视频] mpv 启动失败";
        delete proc;
        return nullptr;
    }
    videoProcess=proc;
    qint64 vpid=proc->processId();
    qDebug()<<"[视频] 已启动 PID"<<vpid<<"geom"<<geom;
    assignProcessToJob(vpid);

    // ===== 登记（用 videoClasses 存每个视频的完整信息） =====
    QString regKey=cls.isEmpty()?QString("__video_%1").arg(vpid):cls;
    QVariantMap info;
    info["process"]=QVariant::fromValue<QProcess*>(proc);
    info["pid"]=QString::number(vpid);
    info["hwnd"]=(quintptr)0;
    info["path"]=path;
    info["pipe"]=pipeName;
    info["linkTarget"]=linkTargetKey;
    info["targetPos"]=pos;
    info["targetSize"]=QSize(winW,winH);
    videoClasses[regKey]=info;

    // ===== 占位符（供阵列/动画系统识别） =====
    QWidget*ph=new QWidget(this);
    ph->setWindowFlags(Qt::Tool|Qt::FramelessWindowHint);
    ph->setAttribute(Qt::WA_DontShowOnScreen);
    ph->setAttribute(Qt::WA_TransparentForMouseEvents,true);
    ph->resize(winW,winH);
    ph->move(pos);
    ph->hide();
    ph->setProperty("_videoHwnd",(quintptr)0);
    ph->setProperty("_videoKey",regKey);
    ph->setProperty("_pid",QString::number(vpid));
    ph->setProperty("_arrayGroupName",grp);
    ph->setProperty("_target_opacity",opacity);
    if(!linkTargetKey.isEmpty())ph->setProperty("_link_target_key",linkTargetKey);

    namedWindows[regKey]=ph;
    registerWindowClass(ph,regKey);
    if(!grp.isEmpty())registerWindowGroup(ph,grp);
    currentWindows.append(ph);

    // ===== 查句柄 + 应用样式（重试 300 次 × 20ms，共约 6 秒） =====
    struct FindState{int attempt=0;HWND found=nullptr;};
    auto state=std::make_shared<FindState>();
    QPointer<QProcess> procRef(proc);
    QPointer<QWidget> phRef(ph);
    QJsonObject ctrlCopy=ctrl;
    auto doFind=std::make_shared<std::function<void()>>();
    *doFind=[this,state,procRef,phRef,vpid,regKey,ctrlCopy,
             showInTaskbar,resizable,opacity,customEnabled,customW,customH,
             winW,winH,pos,doFind](){
        if(!procRef)return;
        if(state->attempt>=300)return;
        state->attempt++;
        HWND hwnd=nullptr;
        struct Ctx{HWND*out;qint64 pid;};
        Ctx ctx{&hwnd,vpid};
        EnumWindows([](HWND h,LPARAM lp)->BOOL{
            auto*c=(Ctx*)lp;
            if(!IsWindowVisible(h))return TRUE;
            if(GetParent(h)!=0)return TRUE;
            DWORD wp=0;
            GetWindowThreadProcessId(h,&wp);
            if((qint64)wp==c->pid){*(c->out)=h;return FALSE;}
            return TRUE;
        },(LPARAM)&ctx);
        if(!hwnd){QTimer::singleShot(20,this,*doFind);return;}
        state->found=hwnd;
        qDebug()<<"[视频] 找到窗口 hwnd=0x"<<QString::number((quintptr)hwnd,16);
        if(phRef)phRef->setProperty("_videoHwnd",(quintptr)hwnd);
        auto it=videoClasses.find(regKey);
        if(it!=videoClasses.end())(*it)["hwnd"]=(quintptr)hwnd;

        HWND f=hwnd;
        auto applyOnce=[this,f,showInTaskbar,resizable,opacity,ctrlCopy,
                        customEnabled,customW,customH,winW,winH,pos](){
            if(!IsWindow(f))return;
            applyMpvVideoWindowStyles(f,showInTaskbar,resizable,opacity,ctrlCopy,
                                       customEnabled,customW,customH,pos.x(),pos.y());
        };
        applyOnce();
        for(int d:{300,800,1500,2500}){
            QTimer::singleShot(d,this,applyOnce);
        }

        // 若透明度 < 1.0，启动持久维护定时器（防止 mpv 重建窗口把层样式丢掉）
        if(opacity < 1.0){
            quintptr hw = (quintptr)f;
            QTimer* mt = new QTimer(this);
            mt->setInterval(500);
            QObject::connect(mt, &QTimer::timeout, this, [hw, opacity](){
                HWND h = (HWND)hw;
                if(!IsWindow(h)) return;
                LONG_PTR ex = GetWindowLongPtrW(h, GWL_EXSTYLE);
                if(!(ex & WS_EX_LAYERED)) SetWindowLongPtrW(h, GWL_EXSTYLE, ex | WS_EX_LAYERED);
                BYTE alpha = (BYTE)qBound(0, int(255 * opacity), 255);
                SetLayeredWindowAttributes(h, 0, alpha, LWA_ALPHA);
            });
            mt->start();
        }
    };
    (*doFind)();

    // ===== 生命周期 =====
    if(life>0){
        QTimer::singleShot(life,this,[this,regKey](){
            stopVideoPlayerForClass(regKey);
        });
    }

    startVideoMonitor();
    return ph;
}

void CzePlayer::applyMpvVideoWindowStyles(HWND hwnd,bool showInTaskbar,bool resizable,
                                           double opacity,const QJsonObject&ctrl,
                                           bool customSize,int cw,int ch,int px,int py){
    if(!hwnd || !IsWindow(hwnd))return;
    // 注意：GWL_EXSTYLE / WS_CAPTION 等在 MinGW 的 windows.h 里是宏，
    // 不能拿来做局部变量名，这里改用我自己的名字，值直接写数字。
    const LONG_PTR kGwlExStyle   = -20;
    const LONG_PTR kGwlStyle     = -16;
    const LONG_PTR kWsCaption    = 0x00C00000L;
    const LONG_PTR kWsSysMenu    = 0x00080000L;
    const LONG_PTR kWsMaximizeBox= 0x00010000L;
    const LONG_PTR kWsMinimizeBox= 0x00020000L;
    const LONG_PTR kWsThickFrame = 0x00040000L;
    const LONG_PTR kWsExToolWindow = 0x00000080L;
    const LONG_PTR kWsExAppWindow  = 0x00040000L;
    const LONG_PTR kWsExLayered    = 0x00080000L;

    LONG_PTR ex=GetWindowLongPtrW(hwnd,kGwlExStyle);
    if(!showInTaskbar) ex=(ex|kWsExToolWindow)&~kWsExAppWindow;
    else ex=(ex|kWsExAppWindow)&~kWsExToolWindow;
    SetWindowLongPtrW(hwnd,kGwlExStyle,ex);

    if(opacity<1.0){
        LONG_PTR ex2=GetWindowLongPtrW(hwnd,kGwlExStyle);
        if(!(ex2&kWsExLayered))SetWindowLongPtrW(hwnd,kGwlExStyle,ex2|kWsExLayered);
        BYTE alpha=(BYTE)qBound(0,int(255*opacity),255);
        SetLayeredWindowAttributes(hwnd,0,alpha,LWA_ALPHA);
    } else {
        LONG_PTR ex2=GetWindowLongPtrW(hwnd,kGwlExStyle);
        if(ex2&kWsExLayered)SetWindowLongPtrW(hwnd,kGwlExStyle,ex2&~kWsExLayered);
    }

    bool topmost=ctrl.value("topmost").toBool(true);
    SetWindowPos(hwnd,topmost?HWND_TOPMOST:HWND_NOTOPMOST,0,0,0,0,
                 SWP_NOMOVE|SWP_NOSIZE|SWP_NOACTIVATE);

    QString windowStyle=ctrl.value("window_style").toString("normal_fixed");
    LONG_PTR style=GetWindowLongPtrW(hwnd,kGwlStyle);
    if(windowStyle=="borderless"){
        style&=~(kWsCaption|kWsThickFrame|kWsSysMenu|kWsMinimizeBox|kWsMaximizeBox);
    } else {
        bool closeBtn=ctrl.value("close").toBool(true);
        bool maxBtn=ctrl.value("maximize").toBool(false);
        bool minBtn=ctrl.value("minimize").toBool(false);
        if(!closeBtn)style&=~kWsSysMenu;
        if(!maxBtn)style&=~kWsMaximizeBox;
        if(!minBtn)style&=~kWsMinimizeBox;
        if(!resizable)style&=~kWsThickFrame;
    }
    SetWindowLongPtrW(hwnd,kGwlStyle,style);
    SetWindowPos(hwnd,nullptr,0,0,0,0,
                 SWP_NOMOVE|SWP_NOSIZE|SWP_NOZORDER|SWP_NOACTIVATE|SWP_FRAMECHANGED);

    if(customSize && cw>0 && ch>0){
        MoveWindow(hwnd,px,py,cw,ch,TRUE);
    }
}

void CzePlayer::startVideoMonitor(){
    if(videoMonitor)return;
    videoMonitor=new QTimer(this);
    videoMonitor->setInterval(500);
    connect(videoMonitor,&QTimer::timeout,this,[this](){
        QList<QString> dead;
        for(auto it=videoClasses.begin();it!=videoClasses.end();++it){
            QProcess*p=it->value("process").value<QProcess*>();
            if(!p || p->state()==QProcess::NotRunning) dead.append(it.key());
        }
        for(const QString& k:dead){
            if(namedWindows.contains(k)){
                QWidget*ph=namedWindows.value(k).data();
                if(ph && !ph->property("_arrayGroupName").toString().isEmpty()){
                    QString pid=QString::number((quintptr)ph);
                    arrayRuntime->release(pid);
                }
                namedWindows.remove(k);
            }
            videoClasses.remove(k);
        }
    });
    videoMonitor->start();
}

void CzePlayer::stopVideoPlayerForClass(const QString&cls){
    if(cls.isEmpty())return;
    if(videoClasses.contains(cls)){
        QVariantMap info=videoClasses.value(cls);
        QProcess*p=info.value("process").value<QProcess*>();
        if(p){
            if(p->state()!=QProcess::NotRunning){
                p->terminate();
                if(!p->waitForFinished(2000))p->kill();
            }
            p->deleteLater();
        }
        // 释放阵列槽位
        if(namedWindows.contains(cls)){
            QWidget*ph=namedWindows.value(cls).data();
            if(ph && !ph->property("_arrayGroupName").toString().isEmpty()){
                QString pid=QString::number((quintptr)ph);
                arrayRuntime->release(pid);
            }
            namedWindows.remove(cls);
        }
        videoClasses.remove(cls);
    }
}

void CzePlayer::stopVideoPlayer(){
    for(auto&kv:videoClasses){
        QProcess*p=kv.value("process").value<QProcess*>();
        if(p && p->state()!=QProcess::NotRunning){
            p->terminate();
            if(!p->waitForFinished(2000))p->kill();
        }
        if(p)p->deleteLater();
    }
    videoClasses.clear();
    videoProcess=nullptr;
    // 清理占位符
    for(auto it=namedWindows.begin();it!=namedWindows.end();){
        if(it.value() && it.value()->property("_videoHwnd").isValid()){
            if(it.value()->property("_arrayGroupName").toString()!=""){
                arrayRuntime->release(QString::number((quintptr)it.value().data()));
            }
            it=namedWindows.erase(it);
        } else ++it;
    }
    if(videoMonitor){videoMonitor->stop();videoMonitor->deleteLater();videoMonitor=nullptr;}
}

void CzePlayer::exitProgram(){
    running=false;
    if (watchdogProcess) {
        watchdogProcess->kill();
        watchdogProcess->waitForFinished(1000);
        watchdogProcess->deleteLater();
        watchdogProcess = nullptr;
    }
    killAllMpvProcesses();
    stopVideoPlayer();
    if(audioProcess){audioProcess->terminate();audioProcess->waitForFinished(1000);}
    clearAllEffectLayers();
    if(adjustLayerTimer){adjustLayerTimer->stop();}
    commandExecutor->closeAllPopups();
    QTimer::singleShot(200,qApp,&QApplication::quit);
}

void CzePlayer::registerWindowGroup(QWidget*w,const QString&g){
    if(!w||g.trimmed().isEmpty())return;
    if(!windowGroups[g].contains(w))windowGroups[g].append(w);
}
void CzePlayer::registerWindowClass(QWidget*w,const QString&c){
    if(!w||c.trimmed().isEmpty())return;
    if(!windowClasses[c].contains(w))windowClasses[c].append(w);
}
void CzePlayer::removeWindow(QWidget*w){
    for(auto it=windowGroups.begin();it!=windowGroups.end();++it)it->removeAll(w);
    for(auto it=windowClasses.begin();it!=windowClasses.end();++it)it->removeAll(w);
    if(trackRuntime) trackRuntime->unsubscribe(w);
}

void CzePlayer::killAllMpvProcesses(){
    // 停音频
    if(audioProcess){
        if(audioProcess->state()!=QProcess::NotRunning){
            audioProcess->terminate();
            if(!audioProcess->waitForFinished(2000))audioProcess->kill();
        }
        audioProcess->deleteLater();
        audioProcess=nullptr;
    }
    // 停视频
    if(videoProcess){
        if(videoProcess->state()!=QProcess::NotRunning){
            videoProcess->terminate();
            if(!videoProcess->waitForFinished(2000))videoProcess->kill();
        }
        videoProcess->deleteLater();
        videoProcess=nullptr;
    }
    // 停 mpv 壁纸
    if(mpvWallpaperLifetimeTimer){
        mpvWallpaperLifetimeTimer->stop();
        mpvWallpaperLifetimeTimer->deleteLater();
        mpvWallpaperLifetimeTimer=nullptr;
    }
    if(mpvWallpaperProcess){
        if(mpvWallpaperProcess->state()!=QProcess::NotRunning){
            mpvWallpaperProcess->terminate();
            if(!mpvWallpaperProcess->waitForFinished(2000))mpvWallpaperProcess->kill();
        }
        mpvWallpaperProcess->deleteLater();
        mpvWallpaperProcess=nullptr;
    }
    // wmic 兜底
    QProcess::startDetached("cmd.exe",{"/c",
        QString("wmic process where \"ParentProcessId=%1 and Name like '%%mpv%%'\" call terminate")
            .arg(QCoreApplication::applicationPid())});
}

void CzePlayer::startAdjustLayerTimer(){
    if(adjustLayerTimer)return;
    adjustLayerTimer=new QTimer(this);
    adjustLayerTimer->setInterval(100);
    connect(adjustLayerTimer,&QTimer::timeout,this,&CzePlayer::checkAdjustLayers);
    adjustLayerTimer->start();
}

void CzePlayer::checkAdjustLayers(){
    if(adjustLayers.isEmpty())return;
    if(startMs==0)return;
    double cur=(QDateTime::currentMSecsSinceEpoch()-startMs)/1000.0;

    for(const auto&v:adjustLayers){
        auto layer=v.toObject();
        if(layer.value("disabled").toBool(false))continue;
        int id=layer.value("id").toInt();
        double st=cz::jd(layer,"start_s",0);
        double du=cz::jd(layer,"duration_s",0);
        double ed=du>0?st+du:st+999999;

        bool isActive=activeEffectLayers.contains(id);
        if(st<=cur && cur<=ed){
            if(!isActive)activateEffectLayer(layer);
        } else {
            if(isActive)deactivateEffectLayer(id);
        }
    }
}

void CzePlayer::activateAdjustLayersForClass(const QString&cls){
    for(const auto&v:adjustLayers){
        auto layer=v.toObject();
        if(layer.value("disabled").toBool(false))continue;
        if(layer.value("target_class").toString()==cls){
            int id=layer.value("id").toInt();
            if(!activeEffectLayers.contains(id))activateEffectLayer(layer);
        }
    }
}

void CzePlayer::activateEffectLayer(const QJsonObject&layer){
    int id=layer.value("id").toInt();
    if(activeEffectLayers.contains(id))return;

    auto params=layer.value("effect_params").toObject();
    if(params.isEmpty())params=layer;

    auto*el=new EffectLayer();
    el->mode=params.value("mode").toString("故障");
    el->glitchStrength=params.value("glitch_strength").toInt(10);
    el->pixelSize=params.value("pixel_size").toInt(8);
    el->intensity=params.value("intensity").toInt(5);
    el->useLocal=params.value("local_enabled").toBool(true);
    el->setBorderEnabled(params.value("border_enabled").toBool(true));
    el->setInterceptEnabled(params.value("intercept_enabled").toBool(false));

    // 颜色
    QColor mainC(params.value("color").toString("#00FF00"));
    if(!mainC.isValid())mainC=QColor(0,255,0);
    QColor offC((mainC.red()+30)%256,(mainC.green()+60)%256,(mainC.blue()+90)%256);
    QColor blkC((mainC.red()+180)%256,(mainC.green()+180)%256,(mainC.blue()+180)%256);
    el->setGlitchColors(mainC,offC,blkC);

    // 局部区域
    double axp=params.value("area_x").toDouble(0);
    double ayp=params.value("area_y").toDouble(0);
    double awp=params.value("area_width").toDouble(30);
    double ahp=params.value("area_height").toDouble(30);
    if(el->useLocal){
        if(awp<=0||ahp<=0){
            awp=30;ahp=30;
            axp=QRandomGenerator::global()->bounded(0,qMax(1,int(100-awp)));
            ayp=QRandomGenerator::global()->bounded(0,qMax(1,int(100-ahp)));
        }
        el->setEffectRectPercent(axp,ayp,awp,ahp);
    } else {
        el->setEffectRectPercent(0,0,100,100);
    }

    // 注册
    QString layerCls=layer.value("window_class").toString();
    QString layerGrp=layer.value("window_group").toString();
    if(!layerCls.isEmpty()){
        registerWindowClass(el,layerCls);
        namedWindows[layerCls]=el;
    }
    if(!layerGrp.isEmpty())registerWindowGroup(el,layerGrp);
    currentWindows.append(el);

    // 入场
    QJsonObject tr=layer.value("transition").toObject();
    QRect geo=cz::screenGeom();
    bool applied=transitionManager->applyEnterInitial(el,tr,geo,1.0);
    if(!applied)el->setWindowOpacity(1.0);
    el->show(); el->raise();

    activeEffectLayers.insert(id,el);

    // 播入场
    if(!tr.isEmpty()){
        auto en=tr.value("enter").toObject();
        if(en.isEmpty())en=tr;
        if(!en.isEmpty())transitionManager->playEnter(el,en,geo);
    }
}

void CzePlayer::deactivateEffectLayer(int id){
    if(!activeEffectLayers.contains(id))return;
    auto ref=activeEffectLayers.take(id);
    if(!ref)return;

    // 注销
    for(auto it=windowClasses.begin();it!=windowClasses.end();){
        it->removeAll(ref.data());
        if(it->isEmpty())it=windowClasses.erase(it);
        else ++it;
    }
    for(auto it=windowGroups.begin();it!=windowGroups.end();){
        it->removeAll(ref.data());
        if(it->isEmpty())it=windowGroups.erase(it);
        else ++it;
    }
    for(auto it=namedWindows.begin();it!=namedWindows.end();){
        if(it.value()==ref)it=namedWindows.erase(it);
        else ++it;
    }
    currentWindows.removeAll(ref);

    // 查出 exit 配置（兼容字符串/对象两种写法）
    QJsonObject exitCfg;
    for(const auto&v:adjustLayers){
        auto layer=v.toObject();
        if(layer.value("id").toInt()==id){
            auto tr=layer.value("transition").toObject();
            if(tr.contains("exit")){
                auto ev=tr.value("exit");
                if(ev.isObject())exitCfg=ev.toObject();
                else if(ev.isString())exitCfg=QJsonObject{{"type",ev.toString()}};
            }
            break;
        }
    }

    QPointer<EffectLayer> wr=ref;
    auto finish=[wr](){
        if(wr){wr->close();wr->deleteLater();}
    };
    if(!exitCfg.isEmpty() && transitionManager){
        transitionManager->playExit(wr,exitCfg,finish);
    } else {
        finish();
    }
}

void CzePlayer::deactivateAdjustLayersForClass(const QString&cls){
    for(const auto&v:adjustLayers){
        auto layer=v.toObject();
        if(layer.value("target_class").toString()==cls){
            int id=layer.value("id").toInt();
            if(activeEffectLayers.contains(id))deactivateEffectLayer(id);
        }
    }
}

void CzePlayer::clearAllEffectLayers(){
    QList<int> ids=activeEffectLayers.keys();
    for(int id:ids)deactivateEffectLayer(id);
    activeEffectLayers.clear();
}

void CzePlayer::bindAdjustLayerCleanup(QWidget*popup,const QString&cls){
    if(!popup||cls.isEmpty())return;
    // 用 QPointer 防止窗口关闭后调不到
    QObject::connect(popup,&QObject::destroyed,this,[this,cls](){
        deactivateAdjustLayersForClass(cls);
    });
}

QWidget* CzePlayer::buildClassWidget(const QJsonObject& classData, const QString& className){
    int ww = cz::ji(classData,"width",900);
    int wh = cz::ji(classData,"height",400);
    QString bgColor = classData.value("bg_color").toString("#FFFFFF");
    auto components = classData.value("components").toArray();

    auto* w = new QWidget(nullptr, Qt::Window | Qt::WindowStaysOnTopHint);
    w->setWindowTitle(className);
    w->resize(ww, wh);
    // ===== 窗口图标 =====
    QString iconB64 = classData.value("icon_data_base64").toString();
    if(!iconB64.isEmpty()){
        QByteArray ba = QByteArray::fromBase64(iconB64.toUtf8());
        QPixmap pm;
        if(pm.loadFromData(ba)) w->setWindowIcon(QIcon(pm));
    }

    auto* central = new QWidget(w);
    QPalette centralPal = central->palette();
    centralPal.setColor(QPalette::Window, QColor(bgColor));
    central->setAutoFillBackground(true);
    central->setPalette(centralPal);
    central->setGeometry(0, 0, ww, wh);

    QHash<int, QGroupBox*> groupbox_widgets;
    QHash<int, QTabWidget*> tab_widgets;
    QHash<int, QHash<int, QWidget*>> tab_pages;

    // 第一步：创建所有选项卡
    for(const auto& cv : components){
        auto c = cv.toObject();
        if(c.value("type").toString() != "tabwidget") continue;
        int comp_id = c.value("id").toInt();
        int cx = c.value("x").toInt(50), cy = c.value("y").toInt(50);
        int cw = c.value("width").toInt(200), ch = c.value("height").toInt(120);
        auto titles = c.value("tab_titles").toArray();
        int linked_gb_id = c.value("linked_groupbox_id").toInt(-1);

        QWidget* parent = central;
        if(linked_gb_id != -1 && groupbox_widgets.contains(linked_gb_id))
            parent = groupbox_widgets[linked_gb_id];

        auto* tab = new QTabWidget(parent);
        tab->setStyleSheet("QTabWidget::pane { border: 1px solid #999; background-color: #F8F8F8; }");
        QHash<int, QWidget*> pages;
        for(int i=0; i<titles.size(); i++){
            auto* page = new QWidget();
            page->setStyleSheet("background-color: #F8F8F8;");
            tab->addTab(page, titles[i].toString());
            pages[i] = page;
        }
        tab->setGeometry(cx, cy, cw, ch);
        tab_widgets[comp_id] = tab;
        tab_pages[comp_id] = pages;
    }

    // 第二步：创建所有编组框
    for(const auto& cv : components){
        auto c = cv.toObject();
        if(c.value("type").toString() != "groupbox") continue;
        int comp_id = c.value("id").toInt();
        int cx = c.value("x").toInt(50), cy = c.value("y").toInt(50);
        int cw = c.value("width").toInt(200), ch = c.value("height").toInt(30);
        QString text = c.value("text").toString();
        int linked_tab_id = c.value("linked_tab_id").toInt(-1);
        int linked_tab_page = c.value("linked_tab_page").toInt(-1);
        int linked_gb_id = c.value("linked_groupbox_id").toInt(-1);

        QWidget* parent = central;
        if(linked_tab_id != -1 && linked_tab_page != -1 && tab_pages.contains(linked_tab_id)){
            if(tab_pages[linked_tab_id].contains(linked_tab_page))
                parent = tab_pages[linked_tab_id][linked_tab_page];
        } else if(linked_gb_id != -1 && groupbox_widgets.contains(linked_gb_id)){
            parent = groupbox_widgets[linked_gb_id];
        }

        auto* gb = new QGroupBox(text, parent);
        gb->setStyleSheet("QGroupBox { border: 1px solid #999; border-radius: 4px; margin-top: 10px; background-color: #F8F8F8; } QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 5px 0 5px; }");
        gb->setGeometry(cx, cy, cw, ch);
        groupbox_widgets[comp_id] = gb;
    }

    // 第三步：创建普通控件
    QWidget* focusWidget = nullptr;
    QHash<int, QProgressBar*> progressMap;
    QList<QProgressBar*> progressList;

    for(const auto& cv : components){
        auto c = cv.toObject();
        QString ctype = c.value("type").toString();
        if(ctype == "tabwidget" || ctype == "groupbox") continue;

        int comp_id = c.value("id").toInt();
        int cx = cz::ji(c,"x",50), cy = cz::ji(c,"y",50);
        int cw = cz::ji(c,"width",100), ch = cz::ji(c,"height",30);
        QString text = c.value("text").toString();
        int linked_tab_id = cz::ji(c,"linked_tab_id",-1);
        int linked_tab_page = cz::ji(c,"linked_tab_page",-1);
        int linked_gb_id = cz::ji(c,"linked_groupbox_id",-1);

        QWidget* parent = central;
        if(linked_tab_id != -1 && linked_tab_page != -1 && tab_pages.contains(linked_tab_id)){
            if(tab_pages[linked_tab_id].contains(linked_tab_page))
                parent = tab_pages[linked_tab_id][linked_tab_page];
        } else if(linked_gb_id != -1 && groupbox_widgets.contains(linked_gb_id)){
            parent = groupbox_widgets[linked_gb_id];
        }

        auto fontData = c.value("font").toObject();
        QFont f(fontData.value("family").toString("Microsoft YaHei"), cz::ji(fontData,"size",11));
        QString color = fontData.value("color").toString("#000000");
        QString baseStyle = QString("color: %1; background: transparent;").arg(color);

        QWidget* child = nullptr;
        if(ctype == "label"){
            auto* lbl = new QLabel(text, parent);
            lbl->setFont(f);
            lbl->setStyleSheet(baseStyle);
            // 绑定进度条
            int linkedPid = cz::ji(c,"linked_progress_id",-1);
            if(linkedPid != -1){
                lbl->setProperty("_linked_progress_id", linkedPid);
            }
            // 悬浮 / 按下效果
            QString hoverText = c.value("hover_text").toString();
            QString pressedText = c.value("pressed_text").toString();
            if(!hoverText.isEmpty() || !pressedText.isEmpty()){
                lbl->setProperty("_normal_text", text);
                lbl->setProperty("_hover_text", hoverText);
                lbl->setProperty("_pressed_text", pressedText);
                lbl->setMouseTracking(true);
                lbl->setObjectName("__hoverLabel");

                struct HoverFilter : public QObject {
                    bool eventFilter(QObject* obj, QEvent* e) override {
                        QLabel* l = qobject_cast<QLabel*>(obj);
                        if(!l) return QObject::eventFilter(obj, e);
                        if(e->type() == QEvent::Enter){
                            QString ht = l->property("_hover_text").toString();
                            if(!ht.isEmpty()) l->setText(ht);
                        } else if(e->type() == QEvent::Leave){
                            QString nt = l->property("_normal_text").toString();
                            l->setText(nt);
                        } else if(e->type() == QEvent::MouseButtonPress){
                            QString pt = l->property("_pressed_text").toString();
                            if(!pt.isEmpty()) l->setText(pt);
                        } else if(e->type() == QEvent::MouseButtonRelease){
                            QString nt = l->property("_normal_text").toString();
                            l->setText(nt);
                        }
                        return QObject::eventFilter(obj, e);
                    }
                };
                for(auto* oldF : lbl->findChildren<QObject*>("__hoverFilter")){
                    lbl->removeEventFilter(oldF); delete oldF;
                }
                auto* hf = new HoverFilter();
                hf->setParent(lbl);
                hf->setObjectName("__hoverFilter");
                lbl->installEventFilter(hf);
            }
            child = lbl;
        } else if(ctype == "entry"){
            auto* edit = new QLineEdit(parent);
            edit->setFont(f);
            QPalette pal = edit->palette();
            pal.setColor(QPalette::Text, QColor(color));
            pal.setColor(QPalette::PlaceholderText, QColor(128,128,128));
            edit->setPalette(pal);
            if(c.value("use_placeholder").toBool(true) && !text.isEmpty()) edit->setPlaceholderText(text);
            else edit->setText(text);
            if(c.value("default_focus").toBool(false)) focusWidget = edit;
            child = edit;
        } else if(ctype == "button"){
            auto* btn = new QPushButton(text, parent);
            btn->setFont(f);
            btn->setStyleSheet(QString("color: %1;").arg(color));
            if(c.value("default_focus").toBool(false)) focusWidget = btn;
            child = btn;
        } else if(ctype == "progress"){
            auto* pb = new QProgressBar(parent);
            pb->setRange(0, 100);
            int initV = cz::ji(c,"initial_value",50);
            int endV = cz::ji(c,"end_value",100);
            int durS = cz::ji(c,"duration",5);
            pb->setValue(initV);
            pb->setTextVisible(false);
            pb->setStyleSheet("QProgressBar::text { color: transparent; }");
            progressMap[comp_id] = pb;
            progressList.append(pb);
            // 启动进度条动画（每个进度条独立 curStep，避免 static 串台）
            // 关键：timer 的 parent 设为 w（顶层窗口），并打 objectName，
            //       方便 createClassPopup 从池里取出时统一 stop + delete
            QPointer<QProgressBar> pbRef(pb);
            int totalSteps = qMax(1, durS*10);
            double stepInc = double(endV - initV) / totalSteps;
            auto* timer = new QTimer(w);                 // parent 改成 w
            timer->setObjectName("__classAnimTimer");    // 打标记
            timer->setInterval(qMax(1, int(durS*1000.0/totalSteps)));
            auto curStep = std::make_shared<int>(0);
            connect(timer, &QTimer::timeout, pb, [pbRef, initV, endV, stepInc, totalSteps, curStep](){
                if(!pbRef) return;
                if(*curStep >= totalSteps) return;
                (*curStep)++;
                int v = int(initV + stepInc * (*curStep));
                if(v > endV) v = endV;
                pbRef->setValue(v);
            });
            timer->start();
            child = pb;
        } else if(ctype == "radio"){
            auto* rb = new QRadioButton(text, parent);
            rb->setFont(f);
            rb->setStyleSheet(baseStyle);
            if(c.value("default_focus").toBool(false)) focusWidget = rb;
            child = rb;
        } else if(ctype == "checkbox"){
            auto* cb = new QCheckBox(text, parent);
            cb->setFont(f);
            cb->setStyleSheet(baseStyle);
            if(c.value("default_focus").toBool(false)) focusWidget = cb;
            child = cb;
        } else if(ctype == "rectangle"){
            auto* rect = new QLabel(parent);
            QString fillColor = c.value("fill_color").toString("#F0F0F0");
            QString borderColor = c.value("border_color").toString("#DFDFDF");
            bool showBorder = c.value("show_border").toBool(true);
            int borderWidth = c.value("border_width").toInt(1);
            QString borderStyle = showBorder ? QString("%1px solid %2").arg(borderWidth).arg(borderColor) : "none";
            rect->setStyleSheet(QString("background-color: %1; border: %2;").arg(fillColor, borderStyle));
            rect->setAlignment(Qt::AlignCenter);
            if(!text.isEmpty()){
                rect->setText(text);
                rect->setStyleSheet(rect->styleSheet() + QString("color: %1; font-family: %2; font-size: %3px;")
                                    .arg(color, fontData.value("family").toString("Microsoft YaHei"))
                                    .arg(cz::ji(fontData,"size",11)));
            }
            QString hoverColor = c.value("hover_color").toString();
            QString pressedColor = c.value("pressed_color").toString();
            if(!hoverColor.isEmpty() || !pressedColor.isEmpty()){
                rect->setProperty("_fill_color", fillColor);
                rect->setProperty("_hover_color", hoverColor);
                rect->setProperty("_pressed_color", pressedColor);
                rect->setProperty("_rect_initial_style", rect->styleSheet());
                rect->setMouseTracking(true);
                rect->setObjectName("__hoverRect");

                struct RectHoverFilter : public QObject {
                    bool eventFilter(QObject* obj, QEvent* e) override {
                        QLabel* l = qobject_cast<QLabel*>(obj);
                        if(!l) return QObject::eventFilter(obj, e);
                        QString initS = l->property("_rect_initial_style").toString();
                        QString fc = l->property("_fill_color").toString();
                        if(e->type() == QEvent::Enter){
                            QString hc = l->property("_hover_color").toString();
                            if(!hc.isEmpty() && hc != fc) l->setStyleSheet(initS.replace(fc, hc));
                        } else if(e->type() == QEvent::Leave){
                            l->setStyleSheet(initS);
                        } else if(e->type() == QEvent::MouseButtonPress){
                            QString pc = l->property("_pressed_color").toString();
                            if(!pc.isEmpty() && pc != fc) l->setStyleSheet(initS.replace(fc, pc));
                        } else if(e->type() == QEvent::MouseButtonRelease){
                            l->setStyleSheet(initS);
                        }
                        return QObject::eventFilter(obj, e);
                    }
                };
                for(auto* oldF : rect->findChildren<QObject*>("__hoverFilter")){
                    rect->removeEventFilter(oldF); delete oldF;
                }
                auto* rf = new RectHoverFilter();
                rf->setParent(rect);
                rf->setObjectName("__hoverFilter");
                rect->installEventFilter(rf);
            }
            child = rect;
        } else if(ctype == "image"){
            auto* lbl = new QLabel(parent);
            lbl->setAlignment(Qt::AlignCenter);
            QString base64 = c.value("image_data_base64").toString();
            if(!base64.isEmpty()){
                QByteArray ba = QByteArray::fromBase64(base64.toUtf8());
                QPixmap pm;
                if(pm.loadFromData(ba)){
                    QString mode = c.value("display_mode").toString("填充");
                    if(mode == "填充"){
                        lbl->setPixmap(pm.scaled(cw-10, ch-10, Qt::KeepAspectRatioByExpanding, Qt::SmoothTransformation));
                    } else if(mode == "适应"){
                        lbl->setPixmap(pm.scaled(cw-10, ch-10, Qt::KeepAspectRatio, Qt::SmoothTransformation));
                    } else if(mode == "拉伸"){
                        lbl->setPixmap(pm);
                        lbl->setScaledContents(true);
                    } else if(mode == "居中"){
                        lbl->setPixmap(pm);
                    } else {
                        lbl->setPixmap(pm);
                    }
                }
            } else {
                // 默认占位图
                QString defPath = QDir(QCoreApplication::applicationDirPath()).filePath("img/MDI/imgUI.png");
                if(QFile::exists(defPath)){
                    QPixmap pm(defPath);
                    if(!pm.isNull())
                        lbl->setPixmap(pm.scaled(cw-10, ch-10, Qt::KeepAspectRatio, Qt::SmoothTransformation));
                }
            }
            bool showBorder = c.value("show_border").toBool(false);
            bool transparent = c.value("transparent").toBool(true);
            QString bg = transparent ? "transparent" : "#E8E8E8";
            QString border = showBorder ? "1px solid #999;" : "none;";
            lbl->setStyleSheet(QString("background-color: %1; border: %2").arg(bg, border));
            child = lbl;
        }

        if(child){
            child->setGeometry(cx, cy, cw, ch);
        }
    }

    // 焦点
    if(focusWidget){
        focusWidget->setFocus();
        if(focusWidget->inherits("QLineEdit")){
            static_cast<QLineEdit*>(focusWidget)->selectAll();
        }
    }

    // 标签链接进度条
    for(auto* lbl : w->findChildren<QLabel*>()){
        int linkedPid = cz::vInt(lbl->property("_linked_progress_id"), -1);
        if(linkedPid != -1 && progressMap.contains(linkedPid)){
            auto* pb = progressMap[linkedPid];
            auto* timer = new QTimer(w);                 // parent 改成 w
            timer->setObjectName("__classAnimTimer");    // 打标记
            timer->setInterval(100);
            QPointer<QLabel> lblRef(lbl);
            QPointer<QProgressBar> pbRef(pb);
            connect(timer, &QTimer::timeout, lbl, [lblRef, pbRef](){
                if(lblRef && pbRef) lblRef->setText(QString("%1%").arg(pbRef->value()));
            });
            timer->start();
            lbl->setText(QString("%1%").arg(pb->value()));
        }
    }

    // 悬浮 / 按下效果：暂未实现（保留属性，后续可加自定义 QLabel 子类）

    return w;
}

QWidget* CzePlayer::createClassPopup(const QJsonObject&cze, int life, const QString&cls,
                                     const QString&grp, const QJsonObject&tr,
                                     const std::optional<QPoint>&arraySlot){
    QString className = cze.value("selected_class_name").toString();
    if(className.isEmpty()){ qWarning() << "  错误: 未选择有效的模类"; return nullptr; }

    QJsonObject classData;
    for(auto it = classDataProject.begin(); it != classDataProject.end(); ++it){
        auto cdata = it.value().toObject();
        QString dispName = cdata.value("_original_filename").toString();
        if(dispName.isEmpty()) dispName = it.key().section('_', 0, 0);
        if(dispName == className){ classData = cdata; break; }
    }
    if(classData.isEmpty()){ qWarning() << "  错误: 未找到模类数据: " << className; return nullptr; }

    int ww = cz::ji(classData,"width",900);
    int wh = cz::ji(classData,"height",400);

    // ===== 窗口样式（完全以 class_data 为准） =====
    QString windowStyle = classData.value("window_style").toString("normal_fixed");
    bool topmost = classData.value("window_topmost").toBool(true);
    bool escClose = classData.value("esc_close").toBool(true);
    bool resizable = classData.value("resizable").toBool(true);
    bool closeBtn = classData.value("close_btn").toBool(true);
    bool maxBtn = classData.value("maximize_btn").toBool(true);
    bool minBtn = classData.value("minimize_btn").toBool(true);
    bool helpBtn = classData.value("help_btn").toBool(false);
    bool allButtonsFalse = (!minBtn && !maxBtn && !closeBtn);
    bool taskbar_show = classData.value("taskbar_show").toBool(true);

    bool window_background = classData.value("window_background").toBool(true);
    bool window_material = classData.value("window_material").toBool(false);

    double opacity = qBound(0.0, classData.value("window_opacity").toInt(100)/100.0, 1.0);

    // ===== 构建窗口（优先从对象池取） =====
    QWidget* w = nullptr;
    if(!classWidgetPool[className].isEmpty()){
        w = classWidgetPool[className].takeFirst();
        w->setProperty("_in_pool", false);          // 取出后清标记
        // 清掉上一次残留的动画定时器
        for(auto* oldTimer : w->findChildren<QTimer*>("__classAnimTimer")){
            oldTimer->stop();
            delete oldTimer;
        }
        // 清掉上一次残留的透明状态
        cz::removeColorKey((HWND)w->winId());
        w->setAttribute(Qt::WA_TranslucentBackground, false);
        w->setAttribute(Qt::WA_NoSystemBackground, false);
        w->setStyleSheet("");

        // 清掉上一次残留的 hover/pressed 状态
        for(auto* lbl : w->findChildren<QLabel*>("__hoverLabel")){
            if(lbl->property("_normal_text").isValid()){
                lbl->setText(lbl->property("_normal_text").toString());
            }
        }
        for(auto* rect : w->findChildren<QLabel*>("__hoverRect")){
            if(rect->property("_rect_initial_style").isValid()){
                rect->setStyleSheet(rect->property("_rect_initial_style").toString());
            }
        }

        qDebug() << "  [模类框] 从池中取出:" << className;
    } else {
        w = buildClassWidget(classData, className);
        w->setProperty("_in_pool", false);
        qDebug() << "  [模类框] 池空，新建:" << className;
    }

    // 应用窗口标志
    Qt::WindowFlags flags = Qt::Window;
    if(topmost) flags |= Qt::WindowStaysOnTopHint;
    if(!taskbar_show) flags |= Qt::Tool;

    if(windowStyle == "borderless"){
        flags |= Qt::FramelessWindowHint;
    } else if(windowStyle == "tool_fixed"){
        flags |= Qt::Tool;
        if(closeBtn) flags |= Qt::WindowCloseButtonHint;
    } else if(allButtonsFalse){
        flags |= Qt::CustomizeWindowHint | Qt::WindowTitleHint;
    } else {
        if(minBtn) flags |= Qt::WindowMinimizeButtonHint;
        if(maxBtn && !helpBtn) flags |= Qt::WindowMaximizeButtonHint;
        if(closeBtn) flags |= Qt::WindowCloseButtonHint;
        if(helpBtn) flags |= Qt::WindowContextHelpButtonHint;
    }
    w->setWindowFlags(flags);
    if(!resizable) w->setFixedSize(ww, wh);
    w->setWindowOpacity(opacity);
    w->setProperty("_target_opacity", opacity);

    // ===== 材质与色键透明处理 =====
    bool useColorKey = false;
    bool applyMaterial = false;

    if (window_material && window_background) {
        w->setAttribute(Qt::WA_TranslucentBackground, true);
        w->setAttribute(Qt::WA_NoSystemBackground, true);
        applyMaterial = true;
    } else if (!window_background) {
        if (windowStyle == "borderless") {
            w->setAttribute(Qt::WA_TranslucentBackground, true);
            w->setAttribute(Qt::WA_NoSystemBackground, true);
        } else {
            useColorKey = true;
            w->setAutoFillBackground(true);
            w->setStyleSheet("background-color: rgb(1,2,3);");
        }
    }

    // ===== 位置 =====
    QPoint pos;
    if(arraySlot){
        pos = QPoint(int(arraySlot->x()-ww/2.0), int(arraySlot->y()-wh/2.0));
    } else if(cze.contains("window_position")){
        pos = calcPosition(cze.value("window_position").toObject(), QSize(ww, wh));
    } else {
        pos = QPoint((screenWidth-ww)/2, (screenHeight-wh)/2);
    }

    // ===== 模类动画轨道预对齐 =====
    if(!grp.isEmpty() || !cls.isEmpty()){
        AnimationTrack* track = nullptr;
        if(!grp.isEmpty()) track = trackRuntime->find("group", grp);
        if(!track && !cls.isEmpty()) track = trackRuntime->find("class", cls);
        if(track) {
            pos = track->peekPosition(pos.x(), pos.y(), ww, wh);
            qDebug() << "  [模类框] 创建时预对齐到:" << pos;
        }
    }

    w->move(pos);
    QRect targetRect(pos, QSize(ww, wh));

    // ===== ESC 关闭（先清掉旧的 shortcut，避免池复用时累积） =====
    for(auto* oldSc : w->findChildren<QShortcut*>()){
        delete oldSc;
    }
    if(escClose){
        auto* sc = new QShortcut(QKeySequence(Qt::Key_Escape), w);
        sc->setObjectName("__classEscShortcut");
        QObject::connect(sc, &QShortcut::activated, w, [w](){
            if(w->inherits("RegularPopup")){
                QMetaObject::invokeMethod(w, "closeWindow", Qt::QueuedConnection);
            } else {
                w->close();
            }
        });
    }

    // ===== 注册 =====
    if(!cls.isEmpty()){ registerWindowClass(w, cls); namedWindows[cls] = w; }
    if(!grp.isEmpty()) registerWindowGroup(w, grp);
    currentWindows.append(w);
    w->setProperty("_class_destroy_mode", cze.value("window_class_destroy_mode").toString("destroy"));
    w->setProperty("_arrayGroupName", grp);

    // ===== 入场动画首帧 + 显示 =====
    bool applied = transitionManager->applyEnterInitial(w, tr, targetRect, opacity);
    if(!applied){ w->move(pos); w->setWindowOpacity(opacity); }
    w->show(); w->raise(); w->activateWindow();

    // 注入透明与材质
    if (useColorKey) {
        cz::applyColorKey((HWND)w->winId());
    }
    if (applyMaterial) {
        cz::enableAcrylic((HWND)w->winId());
    }

    // 播入场动画
    if(!tr.isEmpty()){
        auto en = tr.value("enter").toObject();
        if(en.isEmpty()) en = tr;
        if(!en.isEmpty()){
            transitionManager->playEnter(w, en, targetRect);
        }
    }

    // ===== 出场动画（关闭时）=====
    QPointer<QWidget> wRef(w);
    QJsonObject trCopy = tr;
    QString clsCopy = cls;
    QString grpCopy = grp;
    QString classNameCopy = className;
    auto doClose = [this, wRef, trCopy, clsCopy, grpCopy, classNameCopy](){
        if(!wRef) return;
        QWidget* ww2 = wRef.data();
        if(!ww2) return;

        // 清理上一次的透明与材质
        cz::removeColorKey((HWND)ww2->winId());

        // 防止同一窗口被重复 doClose（life 定时器 + 用户点 X 可能双重触发）
        if(ww2->property("_in_pool").toBool()) return;
        ww2->setProperty("_in_pool", true);

        // 阵列：释放槽位
        if(!grpCopy.isEmpty()){
            arrayRuntime->release(QString::number((quintptr)ww2));
        }
        // 脱壳缓存
        if(!clsCopy.isEmpty() && ww2->property("_class_destroy_mode").toString() == "shell"){
            classGeometryCache[clsCopy] = {ww2->x(), ww2->y(), ww2->width(), ww2->height()};
        }
        // 清理注册
        if(!clsCopy.isEmpty()) namedWindows.remove(clsCopy);
        removeWindow(ww2);
        currentWindows.removeAll(ww2);

        // 关闭结束：hide + 放回对象池（不 deleteLater，池满才销毁）
        QPointer<QWidget> wwRef(ww2);
        auto finalizeToPool = [this, wwRef, classNameCopy](){
            QWidget* w2 = wwRef.data();
            if(!w2) return;
            w2->hide();
            if(!classNameCopy.isEmpty() && classWidgetPool[classNameCopy].size() < 4){
                classWidgetPool[classNameCopy].append(w2);
                qDebug() << "  [模类框] 归还到池:" << classNameCopy
                         << " 池大小:" << classWidgetPool[classNameCopy].size();
            } else {
                w2->deleteLater();
            }
        };

        // 播出场动画
        if(!trCopy.isEmpty()){
            auto ex = trCopy.value("exit").toObject();
            if(ex.isEmpty()) ex = trCopy;
            if(!ex.isEmpty()){
                transitionManager->playExit(ww2, ex, [finalizeToPool](){ finalizeToPool(); });
                return;
            }
        }
        finalizeToPool();
    };

    // 覆盖 closeEvent（用 CloseHook 事件过滤器，不走 QVariant）
    struct CloseHook : public QObject {
        std::function<void()> fn;
        bool handled = false;
        bool eventFilter(QObject* obj, QEvent* e) override {
            if(e->type() == QEvent::Close){
                if(handled) return true;
                handled = true;
                if(fn) fn();
                return true;
            }
            return QObject::eventFilter(obj, e);
        }
    };
    // 先清掉窗口上已有的 CloseHook（池复用时避免累积）
    for(auto* oldHook : w->findChildren<QObject*>("__classCloseHook")){
        w->removeEventFilter(oldHook);
        delete oldHook;
    }
    auto* hook = new CloseHook();
    hook->setParent(w);
    hook->setObjectName("__classCloseHook");    // 用 objectName 识别，方便下次清
    hook->fn = doClose;
    w->installEventFilter(hook);

    // 生命周期
    if(life > 0){
        QTimer::singleShot(life, this, [this, doClose](){ doClose(); });
    }

    qDebug() << "  【对了】模类窗口展示: " << className;
    return w;
}

void CzePlayer::showNotice(const QString&title,const QString&message,int timeoutMs){
    // 通过托盘图标发通知（有托盘时）
    static QSystemTrayIcon* noticeTray=nullptr;
    if(!noticeTray && QSystemTrayIcon::isSystemTrayAvailable()){
        QIcon ico;
        QString ip=QDir(QCoreApplication::applicationDirPath()).filePath("ico/zhanwei.ico");
        if(QFile::exists(ip))ico=QIcon(ip);
        if(ico.isNull())ico=qApp->style()->standardIcon(QStyle::SP_ComputerIcon);
        noticeTray=new QSystemTrayIcon(ico,this);
        noticeTray->show();
    }
    if(noticeTray){
        noticeTray->showMessage(title.isEmpty()?"xxdz Itoc":title,
                                message,QSystemTrayIcon::Information,
                                qBound(1000,timeoutMs,30000));
    } else {
        MessageBoxW(nullptr,(LPCWSTR)message.utf16(),(LPCWSTR)title.utf16(),
                    MB_OK|MB_ICONINFORMATION);
    }
}

void CzePlayer::doMouseEvent(const QString&eventType){
    if(eventType=="click"){
        mouse_event(MOUSEEVENTF_LEFTDOWN,0,0,0,0);
        QThread::msleep(20);
        mouse_event(MOUSEEVENTF_LEFTUP,0,0,0,0);
    } else if(eventType=="double"){
        for(int i=0;i<2;i++){
            mouse_event(MOUSEEVENTF_LEFTDOWN,0,0,0,0);
            QThread::msleep(20);
            mouse_event(MOUSEEVENTF_LEFTUP,0,0,0,0);
            QThread::msleep(50);
        }
    } else if(eventType=="press"){
        mouse_event(MOUSEEVENTF_LEFTDOWN,0,0,0,0);
        mouseLeftHeld=true;
    } else if(eventType=="release"){
        mouse_event(MOUSEEVENTF_LEFTUP,0,0,0,0);
        mouseLeftHeld=false;
    }
}

// ============================================================================
// CZEDATA 内容
// ============================================================================
#define None ""
QString CZEDATA_CONTENT = None;
// ============================================================================

int main(int argc,char*argv[]){
    // ===== 看门狗模式入口 =====
    if (argc >= 4 && QString(argv[1]) == "--itoc-watchdog") {
        QString mutexName = QString::fromLocal8Bit(argv[2]);
        QString parentPidStr = QString::fromLocal8Bit(argv[3]);
        while (true) {
            QThread::msleep(3000);
            HANDLE h = OpenMutexW(SYNCHRONIZE, FALSE, (LPCWSTR)mutexName.utf16());
            if (h) {
                CloseHandle(h);
            } else {
                if (GetLastError() == ERROR_FILE_NOT_FOUND) break; // 主进程已退出
            }
        }
        // 主进程已死，清理其所有 mpv 子进程
        QString cmd = QString("wmic process where \"ParentProcessId=%1 and Name like '%%mpv%%'\" call terminate").arg(parentPidStr);
        QProcess::execute("cmd.exe", QStringList() << "/c" << cmd);
        return 0;
    }

    qputenv("QT_ENABLE_HIGHDPI_SCALING","0");
    qputenv("QT_AUTO_SCREEN_SCALE_FACTOR","0");
    qputenv("QT_SCALE_FACTOR","1");

    QApplication app(argc,argv);
    app.setQuitOnLastWindowClosed(false);

    // 切换工作目录到 exe 所在目录，确保相对路径（img/, video/, mpv/ 等）正确
    QDir::setCurrent(QCoreApplication::applicationDirPath());

    {
        QStringList preferred={"windowsvista","windows11","Windows"};
        bool applied=false;
        for(const QString&s:preferred){
            QStringList keys=QStyleFactory::keys();
            for(const QString&k:keys){
                if(k.compare(s,Qt::CaseInsensitive)==0){
                    if(auto*style=QStyleFactory::create(k)){
                        QApplication::setStyle(style);
                        applied=true;
                        break;
                    }
                }
            }
            if(applied)break;
        }
    }

    HANDLE mtx=CreateMutexW(nullptr,FALSE,L"CzePlayer_Itoc_SingleInstance");
    if(GetLastError()==ERROR_ALREADY_EXISTS)return 0;
    Q_UNUSED(mtx);

    QIcon ico;
    QString ip=QDir(QCoreApplication::applicationDirPath()).filePath("ico/zhanwei.ico");
    if(QFile::exists(ip))ico=QIcon(ip);
    if(ico.isNull())ico=app.style()->standardIcon(QStyle::SP_ComputerIcon);
    app.setWindowIcon(ico);

    CzePlayer player;
    player.czedataContent = CZEDATA_CONTENT; // 注入占位符数据（对应 Python 的 CZEDATA_CONTENT）

    if(QSystemTrayIcon::isSystemTrayAvailable()){
        auto*tray=new QSystemTrayIcon(ico,&app);
        tray->setToolTip(QString::fromUtf8("xxdz Itoc 弹窗程序"));
        auto*menu=new QMenu();
        auto*a1=menu->addAction(QString::fromUtf8("本程序使用 xxdz Itoc 编写"));
        QObject::connect(a1,&QAction::triggered,[](){
            QDesktopServices::openUrl(QUrl("https://xxdz-official.github.io/xxdz-Itoc/OwO.html"));
        });
        menu->addSeparator();
        auto*a2=menu->addAction(QString::fromUtf8("退出"));
        QObject::connect(a2,&QAction::triggered,[&](){player.exitProgram();});
        tray->setContextMenu(menu);
        tray->show();
    }

    QMetaObject::invokeMethod(&player,[&]{ player.run(); },Qt::QueuedConnection);
    return app.exec();
}

#include "main.moc"