"""Graphical onlinePBX installer. All network and CLI work stays off the UI thread."""
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))
import onlinepbx as pbx
import installer_core as core

INK='#142440'
TEXT='#496079'
BLUE='#2455db'
PALE='#eff5ff'
LINE='#d7e1f0'
WHITE='#ffffff'
GREEN='#087769'
NAV='#102744'
FONT='Segoe UI' if core.WIN else 'Helvetica Neue'
MODES={'Системная сеть':'system'}
if core.WIN:MODES['Напрямую к АТС, минуя Exit Node']='direct'
MODES['Локальный туннель · 127.0.0.1']='local'


class Installer:
    def __init__(self,root):
        self.root=root
        root.title('onlinePBX  ·  Установка и настройки')
        root.configure(bg=WHITE)
        root.geometry('846x570')
        root.minsize(846,570)
        root.protocol('WM_DELETE_WINDOW',self.close)
        if (ROOT/'icon.png').is_file():
            self.icon=tk.PhotoImage(file=str(ROOT/'icon.png'))
            root.iconphoto(True,self.icon)
        self.nav=tk.Canvas(root,width=234,bg=NAV,highlightthickness=0)
        self.nav.pack(side='left',fill='y')
        self.main=tk.Frame(root,bg=WHITE,padx=38,pady=26)
        self.main.pack(side='left',fill='both',expand=True)
        self.busy=False
        self.target=core.destination()
        self.exe=None
        self.backup=None
        self.shortcut_warning=False
        self.old_connection=False
        try:self.domain=pbx.domain()
        except pbx.Problem:self.domain=''
        self.old_domain=self.domain
        self.key=''
        self.model=pbx.selection()
        self.network=pbx.saved_network()
        self.step=0
        self.welcome()

    def close(self):
        if self.busy:
            messagebox.showinfo('Идёт установка','Дождитесь завершения текущей операции.',parent=self.root)
        else:
            self.root.destroy()

    def label(self,text,size=15,color=TEXT,bold=False,space=0,parent=None,width=526):
        parent=parent or self.main
        w=tk.Label(parent,text=text,fg=color,bg=parent.cget('bg'),font=(FONT,-size,'bold' if bold else 'normal'),
                   justify='left',anchor='w',wraplength=width,padx=0,pady=0)
        w.pack(fill='x',pady=(space,0))
        return w

    def button(self,parent,title,callback,accent=False,side='right'):
        bg=BLUE if accent else PALE
        fg=WHITE if accent else BLUE
        b=tk.Canvas(parent,height=42,bg=parent.cget('bg'),highlightthickness=0,cursor='hand2',takefocus=True)
        text=b.create_text(17,21,anchor='w',text=title,fill=fg,font=(FONT,-14,'bold'))
        width=b.bbox(text)[2]+17
        b.configure(width=width)
        box=b.create_polygon(1,21,1,1,width-1,1,width-1,41,1,41,1,21,
                             smooth=True,splinesteps=20,fill=bg)
        # Use a shallow radius, retaining a distinct keyboard focus outline.
        b.coords(box,1,10,1,1,10,1,width-10,1,width-1,1,width-1,10,width-1,32,width-1,41,
                 width-10,41,10,41,1,41,1,32)
        b.tag_lower(box)
        b.bind('<Enter>',lambda _:b.itemconfig(box,fill='#153fb9' if accent else '#deebff'))
        b.bind('<Leave>',lambda _:b.itemconfig(box,fill=bg))
        b.bind('<FocusIn>',lambda _:b.itemconfig(box,outline='#64a9ed',width=2))
        b.bind('<FocusOut>',lambda _:b.itemconfig(box,outline=''))
        for event in ('<ButtonRelease-1>','<Return>','<space>'):
            b.bind(event,lambda _:callback())
        b.pack(side=side,padx=(0,6) if side=='left' else (6,0))
        return b

    def page(self,step,title,subtitle):
        self.step=step
        for w in self.main.winfo_children():w.destroy()
        n=self.nav
        n.delete('all')
        for i,h in enumerate((9,20,32,19,26,12)):
            x=26+i*5
            n.create_line(x,46-h/2,x,46+h/2,width=3,fill='#55e0cc',capstyle='round')
        n.create_text(66,45,text='onlinePBX',anchor='w',font=(FONT,-23,'bold'),fill=WHITE)
        n.create_text(26,91,text='ДЛЯ CODEX',anchor='w',font=(FONT,-12,'bold'),fill='#9cb5d1')
        for index,name in enumerate(('Установка','Подключение АТС','Распознавание','Проверка Codex')):
            y=151+index*54
            if index<3:n.create_line(39,y+15,39,y+39,fill='#405979')
            active=index==step
            n.create_oval(26,y-13,52,y+13,fill='#5be5cd' if active else '#233e5c',outline='')
            n.create_text(39,y,text=str(index+1),fill=NAV if active else WHITE,font=(FONT,-13,'bold'))
            n.create_text(65,y,text=name,anchor='w',fill=WHITE if active else '#b0c4dc',font=(FONT,-15,'bold' if active else 'normal'))
        n.create_line(25,450,206,450,fill='#365371')
        n.create_text(26,480,text='●   Локальная обработка',anchor='w',fill='#7ee6d7',font=(FONT,-14,'bold'))
        n.create_text(26,528,text='Версия '+pbx.VERSION,anchor='w',fill='#acc0d7',font=(FONT,-14))
        self.footer=tk.Frame(self.main,bg=WHITE)
        self.footer.pack(side='bottom',fill='x')
        self.label(title,27,INK,True,5)
        self.label(subtitle,15,TEXT,False,9)

    def box(self,space=15):
        frame=tk.Frame(self.main,bg='#f6f9fe',highlightbackground=LINE,highlightthickness=1,padx=15,pady=12)
        frame.pack(fill='x',pady=(space,0))
        return frame

    def welcome(self):
        old=core.installed(self.target)
        self.page(0,'Настройки onlinePBX' if old else 'Установка onlinePBX',
                  'Подключите телефонию к Codex. Записи распознаются на этом компьютере. Для анализа в чат передаётся текст.')
        box=self.box(22)
        heading='Установлена версия '+old if old else 'Папка для установки'
        self.label(heading,16,INK,True,parent=box)
        self.label(str(self.target),13,TEXT,space=5,parent=box,width=485)
        row=tk.Frame(self.main,bg=WHITE)
        row.pack(fill='x',pady=(12,0))
        self.button(row,'Выбрать папку',self.pick,side='left')
        self.button(row,'Найти в Codex',self.detect,side='left')
        if old:
            text='При обновлении сохранятся настройки, ключ и ваш prompt.txt. Закройте ChatGPT и Codex перед заменой программы.' if old!=pbx.VERSION else 'Измените настройки или проверьте подключение. Новые версии загружаются только с вашего согласия.'
        else:
            text='Уже пользовались плагином? Нажмите «Найти в Codex» или выберите папку прежней версии, в которой лежит onlinepbx.py.'
        self.label(text,15,TEXT,space=20)
        if self.old_connection:self.label('Путь подтверждён настройками Codex.',14,GREEN,True,12)
        self.button(self.footer,'Проверить обновления',self.check_update,side='left')
        if old and old!=pbx.VERSION and core.version(old)<core.version(pbx.VERSION):
            self.button(self.footer,'Обновить до '+pbx.VERSION,self.upgrade_local,True)
        else:
            self.button(self.footer,'Продолжить  →',self.credentials,True)
        if old==pbx.VERSION:
            self.button(self.footer,'Codex',self.connection)

    def pick(self):
        selected=filedialog.askdirectory(title='Выберите старую или пустую папку onlinePBX',parent=self.root)
        if not selected:return
        target=Path(selected)
        try:core.validate_target(target)
        except (pbx.Problem,OSError) as e:
            messagebox.showwarning('Папка не подходит',str(e),parent=self.root)
            return
        self.target=target
        self.old_connection=False
        self.welcome()

    def detect(self):
        def find(progress):
            exe=self.exe or core.codex_path()
            if not exe:raise pbx.Problem('Codex CLI не найден. Выберите папку прежней версии вручную.')
            folder=core.old_folder(core.entries(exe))
            if not folder:raise pbx.Problem('Путь к onlinePBX не найден. Выберите прежнюю папку вручную или продолжите новую установку.')
            return folder
        def done(folder):
            self.target=folder
            self.old_connection=True
            self.welcome()
        self.task('Ищем подключение',find,done,self.welcome)

    def credentials(self):
        self.page(1,'Подключение к АТС','Данные для подключения выдаёт администратор onlinePBX.')
        def field(title,value,secret=False):
            self.label(title,14,INK,True,16)
            frame=tk.Frame(self.main,bg=WHITE,highlightbackground='#bbcae0',highlightthickness=1)
            frame.pack(fill='x',pady=(6,0))
            entry=tk.Entry(frame,bg=WHITE,fg=INK,insertbackground=BLUE,relief='flat',bd=0,
                           highlightthickness=0,font=(FONT,-16),show='•' if secret else '')
            entry.pack(fill='x',padx=10,pady=9)
            entry.insert(0,value)
            return entry
        d=field('Домен АТС',self.domain)
        self.label('Например, company.onpbx.ru',13,space=4)
        key=field('API-ключ',self.key,True)
        self.label('Оставьте пустым, чтобы сохранить ключ для прежнего домена.' if self.old_domain
                   else 'Ключ сохраняется в системном хранилище. Без АТС оставьте оба поля пустыми.',13,space=4)
        self.label('Сеть для onlinePBX',14,INK,True,15)
        mode=ttk.Combobox(self.main,values=list(MODES),state='readonly',font=(FONT,-15))
        mode.current(next((i for i,v in enumerate(MODES.values()) if v==self.network),0))
        mode.pack(fill='x',pady=(6,0))
        def next_page():
            domain=d.get().strip().lower()
            token=key.get().strip()
            try:
                if domain:pbx.domain_name(domain)
                if token and not domain:raise pbx.Problem('Укажите домен для этого ключа.')
                if not domain and self.old_domain:raise pbx.Problem('Чтобы сохранить подключение, укажите прежний домен.')
            except pbx.Problem as exc:
                messagebox.showwarning('Проверьте данные',str(exc),parent=self.root)
                return
            self.domain,self.key,self.network=domain,token,MODES[mode.get()]
            self.models()
        self.button(self.footer,'Назад',self.welcome,side='left')
        self.button(self.footer,'Далее  →',next_page,True)
        d.focus_set()

    def models(self):
        self.page(2,'Модель распознавания','Выберите одну модель. Сохранённые файлы пройдут проверку, повторная загрузка не потребуется.')
        for name,title,desc,size in [(pbx.whisper_files.DEFAULT,'GigaAM Multilingual v2','Рекомендуем для русских звонков. Быстро обрабатывает длинные разговоры на процессоре.','804 МБ'),
                                    ('large-v3','Faster-whisper Large V3','Более подробные таймкоды. Требует больше времени и памяти.','3,09 ГБ')]:
            active=self.model==name
            f=self.box()
            f.configure(highlightbackground=BLUE if active else LINE,highlightthickness=2 if active else 1,
                        bg=PALE if active else WHITE,cursor='hand2',takefocus=True)
            state='на диске' if pbx.whisper_files.present(name,pbx.CACHE) else size
            self.label(('◉  ' if active else '○  ')+title+'    ·    '+state,16,BLUE if active else INK,True,parent=f,width=483)
            self.label(desc,14,TEXT,space=6,parent=f,width=483)
            def select(_,key=name):
                self.model=key
                self.models()
            for w in (f,*f.winfo_children()):
                w.bind('<Button-1>',select)
                w.bind('<Return>',select)
                w.bind('<space>',select)
        self.label('Silero VAD включён. Гудки и длинные паузы отфильтровываются до распознавания.',14,GREEN,False,17)
        self.button(self.footer,'Назад',self.credentials,side='left')
        self.button(self.footer,'Сохранить' if self.target==ROOT else 'Установить',self.save,True)

    def save(self):
        self.task('Настраиваем плагин',lambda progress:core.configure(self.target,self.domain,self.key,self.model,
                  self.network,progress),self.saved,self.models)

    def upgrade_local(self):
        old=core.installed(self.target)
        if not old or core.version(old)<(1,2,0):
            messagebox.showinfo('Выберите модель','Эта версия использует новый формат моделей. Проверьте сохранённые настройки и выберите модель для загрузки.',parent=self.root)
            self.credentials()
        elif messagebox.askokcancel('Обновить onlinePBX?',f'Версия {old} → {pbx.VERSION}\n{self.target}\n\nЗакройте ChatGPT и Codex. Предыдущая папка останется рядом как резервная копия.',parent=self.root):
            self.task('Обновляем программу',lambda p:core.install(self.target,p),self.saved,self.welcome)

    def saved(self,backup):
        self.key=''
        self.backup=backup
        if core.WIN:
            def shortcut(progress):
                try:core.start_menu(self.target)
                except (OSError,subprocess.SubprocessError,KeyError):self.shortcut_warning=True
            self.task('Добавляем ярлык в меню «Пуск»',shortcut,lambda _:self.connection(),self.connection)
        else:
            self.connection()

    def reveal(self):
        if core.WIN:os.startfile(self.target)
        else:subprocess.Popen(['/usr/bin/open',str(self.target)])

    def connection(self,message=None):
        self.page(3,'Проверка Codex','Плагин установлен. Проверьте подключение или добавьте onlinePBX в Codex. Ключ АТС для этой проверки не нужен.')
        f=self.box()
        self.label(message or 'Три инструмента для работы со звонками',15,GREEN if message else INK,True,parent=f,width=483)
        self.label('Статус подключения, история звонков и расшифровки.',14,space=6,parent=f,width=483)
        if self.shortcut_warning:self.label('Ярлык создать не удалось. Открывайте Setup.exe из папки программы.',13,space=8)
        if self.backup:self.label('Предыдущая папка сохранена рядом с новой под именем '+self.backup.name,13,space=12)
        self.label('После подключения перезапустите Codex или ChatGPT и в новом локальном чате попросите «Вызови pbx_status».',15,space=16)
        actions=tk.Frame(self.main,bg=WHITE)
        actions.pack(fill='x',pady=(16,0))
        self.button(actions,'Открыть папку',self.reveal,side='left')
        self.button(actions,'Другие способы',self.alternatives,side='left')
        self.button(self.footer,'Готово',self.close,side='left')
        self.button(self.footer,'Подключить к Codex',self.attach,True)
        self.button(self.footer,'Проверить',lambda:self.attach(check=True))

    def attach(self,direct=False,check=False):
        self.task('Проверяем Codex',lambda _:core.connect(self.target,direct,self.exe,check),self.connection,self.alternatives)

    def alternatives(self):
        self.page(3,'Подключение вручную','Если обычная установка недоступна, добавьте сервер через MCP. При прямом подключении доступны инструменты без навыка плагина.')
        def pick_cli():
            path=filedialog.askopenfilename(title='Выберите codex.exe' if core.WIN else 'Выберите codex',parent=self.root)
            if path and Path(path).name.lower() in ('codex','codex.exe'):
                self.exe=path
                self.attach()
        row=tk.Frame(self.main,bg=WHITE)
        row.pack(fill='x',pady=(18,0))
        self.button(row,'Выбрать Codex CLI',pick_cli,side='left')
        self.button(row,'Добавить через MCP',lambda:self.attach(direct=True),side='left')
        self.label('Для самостоятельного добавления выберите тип STDIO и имя onlinepbx. Каждый аргумент укажите отдельно.',14,space=15)
        cmd=core.command(self.target,'serve')
        for title,value in [('Команда',cmd[0]),('Аргументы','\n'.join(cmd[1:]))]:
            def copy(v=value):
                self.root.clipboard_clear()
                self.root.clipboard_append(v)
            f=self.box(9)
            self.button(f,'Копировать',copy)
            self.label(title,14,INK,True,parent=f,width=330)
            self.label(value.replace('\n','  '),12,space=4,parent=f,width=330)
        self.button(self.footer,'Назад',self.connection,side='left')
        self.button(self.footer,'Готово',self.close,True)

    def check_update(self):
        def show(info):
            if info is None:
                messagebox.showinfo('Обновления','Вы используете актуальную версию мастера '+pbx.VERSION+'.',parent=self.root)
                self.welcome()
                return
            ver,_,_,size=info
            self.page(0,'Доступна версия '+ver,f'Загрузка с GitHub · {size/1e6:.0f} МБ')
            self.label('Проверьте путь к плагину и закройте ChatGPT и Codex. Установщик проверит SHA-256 архива. Настройки, ключ и правила оценки сохранятся.',16,space=22)
            self.label(str(self.target),14,INK,True,18)
            self.button(self.footer,'Позже',self.welcome,side='left')
            self.button(self.footer,'Скачать и установить',lambda:self.task('Обновление',lambda progress:core.download(info,progress),handover,self.welcome),True)
        def handover(folder):
            core.launch(folder,'--upgrade-from',str(self.target))
            self.root.destroy()
        self.task('Проверяем GitHub',lambda _:core.latest(pbx.VERSION),show,self.welcome)

    def task(self,title,work,done,back):
        if self.busy:return
        self.busy=True
        self.page(self.step,title,'Пожалуйста, оставьте это окно открытым.')
        detail=self.label('Подготовка…',16,INK,True,65)
        bar=ttk.Progressbar(self.main,mode='indeterminate')
        bar.pack(fill='x',pady=16)
        bar.start(12)
        messages=queue.Queue()
        def report(text,n):
            messages.put(('progress',(text,n)))
        def worker():
            try:messages.put(('done',work(report)))
            except pbx.Problem as exc:messages.put(('error',str(exc)))
            except subprocess.TimeoutExpired:messages.put(('error','Время ожидания истекло. Проверьте подключение и попробуйте снова.'))
            except Exception as exc:
                messages.put(('error','Не удалось завершить операцию ('+type(exc).__name__+'). Проверьте сеть, свободное место и права на папку.'))
        def tick():
            while not messages.empty():
                what,value=messages.get()
                if what=='progress':
                    text,n=value
                    bar.stop()
                    bar.configure(mode='determinate',value=n)
                    detail.configure(text=f'{text}   ·   {n:.0f}%')
                else:
                    self.busy=False
                    bar.stop()
                    if what=='done':
                        try:done(value)
                        except OSError:
                            messagebox.showerror('onlinePBX','Не удалось открыть новую версию. Установите её из ZIP.',parent=self.root)
                            back()
                    else:
                        messagebox.showwarning('onlinePBX',value,parent=self.root)
                        back()
                    return
            self.root.after(80,tick)
        threading.Thread(target=worker,daemon=True).start()
        self.root.after(80,tick)


if __name__=='__main__':
    root=tk.Tk()
    app=Installer(root)
    if sys.argv[1:]==['--self-test']:
        for page in (app.welcome,app.credentials,app.models,app.connection,app.alternatives):
            page()
            root.update_idletasks()
            assert app.footer.winfo_reqwidth() < 560
        root.destroy()
        sys.exit(0)
    if len(sys.argv)==3 and sys.argv[1]=='--upgrade-from':
        app.target=Path(sys.argv[2])
        app.welcome()
        root.after(450,app.upgrade_local)
    root.mainloop()
