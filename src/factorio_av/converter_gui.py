"""Compact bilingual desktop UI with visible option buttons and automatic setup."""
from pathlib import Path
import json
import os
import queue
import time
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk, filedialog, messagebox
from tkinter.scrolledtext import ScrolledText

from .converter_profile import PROFILE
from .desktop_jobs import DesktopJob
from .desktop_runtime import config_path, read_config, save_config, resource_path
from .desktop_i18n import translate
from .media_input import MediaInfo, compatible_contents
from .product import NAME, VERSION

AUDIO_QUALITY_NAMES = {'high':'高质量拟合', 'fast':'快速拟合'}
AUDIO_DEVICE_NAMES = {'cuda':'GPU加速', 'cpu':'仅CPU'}


def color_labels(encodings, default=None, language='zh'):
    return {key:translate(key,language) for key in encodings}


def visible_sections(content):
    if content not in ('av','audio','video'):
        raise ValueError('Unsupported output content')
    return content != 'audio', content != 'video'


def human_duration(seconds, language='zh'):
    value=max(0,int(seconds))
    if language=='en':
        return f'{value//3600}h {value//60%60:02d}m {value%60:02d}s' if value>=3600 else f'{value//60}m {value%60:02d}s'
    return f'{value//3600}小时{value//60%60:02d}分{value%60:02d}秒' if value>=3600 else f'{value//60}分{value%60:02d}秒'


def compact_duration(seconds, language='zh'):
    value=max(0,int(seconds))
    if value>=3600:
        hours,minutes=value//3600,value//60%60
        return f'{hours}h {minutes:02d}m' if language=='en' else f'{hours}小时{minutes:02d}分'
    return human_duration(value,language)


def resource_summary(report, estimated=False, language='zh'):
    risk=(report.get('video_preflight_risk') or {}) if estimated else (report.get('resource_risk') or {})
    values=risk.get('metrics') or {}
    if not values:return ''
    return translate('rom_estimate' if estimated else 'rom_actual',language,
        txt=f"{values.get('txt_bytes',0)/1e6:.2f}",raw=f"{values.get('uncompressed_json_bytes',0)/1e6:.1f}",entities=f"{values.get('entities',0):,}")


def open_local(path):
    path=Path(path)
    if not path.exists():raise ValueError('Path does not exist')
    if os.name=='nt':os.startfile(str(path))
    else:
        import subprocess
        subprocess.Popen(['xdg-open',str(path)])


def preferences_path():
    return Path(os.environ.get('LOCALAPPDATA',Path.home())) / NAME / 'preferences.json'


class MinimalProgress(tk.Canvas):
    """A quiet, flat 3-pixel progress track with no native gradient or frame."""
    def __init__(self, master, **kwargs):
        self.value = 0.
        kwargs.pop('mode', None)
        kwargs.pop('maximum', None)
        super().__init__(master, height=10, background='#ffffff',
                         highlightthickness=0, borderwidth=0, **kwargs)
        self.bind('<Configure>', lambda _:self.redraw())

    def configure(self, cnf=None, **kwargs):
        if 'value' in kwargs:
            self.value = min(100., max(0., float(kwargs.pop('value'))))
        result = super().configure(cnf, **kwargs) if cnf is not None else super().configure(**kwargs)
        if hasattr(self, 'value'):self.redraw()
        return result
    config = configure

    def __getitem__(self, key):
        return self.value if key == 'value' else super().__getitem__(key)

    def redraw(self):
        self.delete('track')
        width=max(1,self.winfo_width());y=self.winfo_height()/2
        self.create_line(2,y,width-2,y,fill='#e5e7eb',width=3,capstyle='round',tags='track')
        if self.value>0:
            self.create_line(2,y,2+(width-4)*self.value/100,y,fill='#343b42',
                             width=3,capstyle='round',tags='track')


class OptionButtons(ttk.Frame):
    """Visible radio choices, indicated by a small circular mark."""
    def __init__(self, master, variable, options, command=None):
        super().__init__(master)
        self.variable=variable;self.buttons={};self.options=tuple(options)
        self.command=command;self.allowed=set(options);self.disabled=False
        font=tkfont.nametofont('FMPBody',root=master)
        self.reserved_choice_width=max(font.measure(translate(key,language))
            for key in self.options for language in ('zh','en'))+29
        for column,key in enumerate(options):
            self.columnconfigure(column,weight=1,uniform='choice')
            button=tk.Radiobutton(self,variable=variable,value=key,indicatoron=True,
                text=key,command=self.changed,relief='flat',borderwidth=0,
                padx=0,pady=3,background='#ffffff',foreground='#262c33',
                selectcolor='#ffffff',activebackground='#ffffff',activeforeground='#101418',
                disabledforeground='#adb3bb',highlightthickness=0,
                font='FMPBody',anchor='w',cursor='hand2')
            button.grid(row=0,column=column,sticky='ew',padx=(0,12 if column<len(options)-1 else 0))
            self.buttons[key]=button
        self.layout_columns=len(options)
        self.bind('<Configure>',self.reflow)

    def reflow(self,event=None):
        available=event.width if event is not None else self.winfo_width()
        if available<=1:return
        # Use bilingual maximum widths rather than the current caption length.
        # Switching language must not change the number of choice columns.
        largest=self.reserved_choice_width
        count=max(1,min(len(self.options),(available+12)//(largest+12)))
        if count==self.layout_columns:return
        self.layout_columns=count
        for column in range(len(self.options)):
            self.columnconfigure(column,weight=1 if column<count else 0,uniform='choice' if column<count else '',minsize=0)
        for index,key in enumerate(self.options):
            self.buttons[key].grid_configure(row=index//count,column=index%count,padx=(0,12 if index%count<count-1 else 0),pady=(0,3 if index>=count else 0))

    def changed(self):
        if self.command:self.command()
    def localize(self, language):
        for key,button in self.buttons.items():button.configure(text=translate(key,language))
        self.reflow()
    def set_enabled(self, enabled=True, allowed=None):
        self.disabled=not enabled
        if allowed is not None:self.allowed=set(allowed)
        for key,button in self.buttons.items():
            button.configure(state='normal' if enabled and key in self.allowed else 'disabled')


class ConverterApp:
    def __init__(self,root,*,job_factory=DesktopJob,auto_check=True,language=None):
        self.root=root;self.job_factory=job_factory;self.events=queue.Queue()
        self.job=None;self.environment_job=None;self.job_action=None;self.busy=False
        self.started_at=None;self.last_blueprint=None;self.last_result=None;self.last_log=None
        self.info=None;self.notices=set();self.environment_report=None
        self.log_lines=[];self.details_window=None;self.log_box=None
        self.status_key='idle';self.status_values={};self.resource_report=None;self.done_seconds=None
        self.eta_range=None;self.eta_scope='stage';self.eta_received=None
        self.total_estimate=None;self.total_estimate_received=None;self.total_estimate_elapsed=0.
        self.pending_conversion=None;self.active_conversion_request=None;self.pending_time_estimate=None
        self.finished_elapsed=None
        self.progress_value=0.;self._wheel_active=False;self.poll_id=None;self.environment_timer=None;self.eta_stage=None
        preferred='zh'
        try:preferred=json.loads(preferences_path().read_text(encoding='utf8')).get('language','zh')
        except (OSError,ValueError,TypeError):pass
        self.language=tk.StringVar(value=language or (preferred if preferred in ('zh','en') else 'zh'))
        self.source=tk.StringVar();self.output=tk.StringVar()
        self.content=tk.StringVar(value='av');self.resolution=tk.StringVar(value='160x90')
        self.color=tk.StringVar(value=PROFILE['default_video_color'])
        self.quality=tk.StringVar(value='high');self.device=tk.StringVar(value='cuda')
        self.root.title(NAME)
        icon = resource_path('assets', 'factorio-media-player.ico')
        icon_png = resource_path('assets', 'factorio-media-player.png')
        self.window_icon = None
        if icon_png.is_file():
            try:
                self.window_icon = tk.PhotoImage(file=str(icon_png))
                self.root.iconphoto(True, self.window_icon)
            except tk.TclError:
                self.window_icon = None
        if icon.is_file():
            try:
                self.root.iconbitmap(str(icon))
                self.root.iconbitmap(default=str(icon))
            except tk.TclError:pass
        self.root.geometry('740x650');self.root.minsize(580,430);self.root.resizable(True,True)
        self.root.configure(background='#ffffff')
        self.available_fonts=set(tkfont.families(root))
        fallback=tkfont.nametofont('TkDefaultFont',root=root).actual('family')
        # One bilingual family keeps Latin and CJK metrics stable across
        # language changes. Fall back once when the application is created.
        self.font_family=next((family for family in ('Microsoft YaHei UI','Microsoft YaHei','Noto Sans CJK SC','Segoe UI','DejaVu Sans') if family in self.available_fonts),fallback)
        self.font_families={'zh':self.font_family,'en':self.font_family}
        self.ui_fonts={key:tkfont.Font(root=root,name=name,family=self.font_family,size=size,weight=weight)
                       for key,name,size,weight in [('body','FMPBody',11,'normal'),('small','FMPSmall',10,'normal'),('title','FMPTitle',17,'bold'),('section','FMPSection',11,'bold')]}
        style=ttk.Style(root)
        if 'clam' in style.theme_names():style.theme_use('clam')
        style.configure('.',background='#ffffff',foreground='#262c33',font='FMPBody')
        style.configure('TFrame',background='#ffffff')
        style.configure('Group.TLabelframe',background='#ffffff',borderwidth=1,
                        relief='solid',bordercolor='#dde2e7',lightcolor='#dde2e7',darkcolor='#dde2e7')
        style.configure('TLabel',background='#ffffff')
        style.configure('Title.TLabel',font='FMPTitle',foreground='#1c242b')
        style.configure('Section.TLabel',font='FMPSection',foreground='#40474e')
        style.configure('Muted.TLabel',foreground='#68717b',font='FMPSmall')
        style.configure('Status.TLabel',font='FMPBody',foreground='#3b434b')
        style.configure('Time.TLabel',font='FMPBody',foreground='#262c33')
        style.configure('TButton',padding=(12,6),borderwidth=1,relief='flat',background='#ffffff',bordercolor='#dce0e5',focuscolor='#ffffff')
        style.map('TButton',background=[('active','#f5f6f7'),('disabled','#ffffff')],foreground=[('disabled','#aab0b7')],bordercolor=[('active','#c1c7ce')])
        style.configure('Primary.TButton',background='#30363d',foreground='#ffffff',bordercolor='#30363d',padding=(18,7))
        style.map('Primary.TButton',background=[('active','#454d56'),('disabled','#d4d8dd')],foreground=[('disabled','#ffffff')])
        style.configure('Input.TButton',background='#30363d',foreground='#ffffff',bordercolor='#30363d',padding=(14,7),font='FMPSection')
        style.map('Input.TButton',background=[('active','#454d56'),('disabled','#d4d8dd')],foreground=[('disabled','#ffffff')])
        style.configure('TEntry',fieldbackground='#fafbfc',bordercolor='#e1e5e9',lightcolor='#e1e5e9',darkcolor='#e1e5e9',padding=7)
        style.map('TEntry',fieldbackground=[('readonly','#fafbfc')],bordercolor=[('focus','#a6afb8')])
        style.configure('Vertical.TScrollbar',background='#dfe3e7',troughcolor='#ffffff',borderwidth=0,arrowsize=10)
        shell=ttk.Frame(root);shell.pack(fill='both',expand=True)
        shell.columnconfigure(0,weight=1);shell.rowconfigure(0,weight=1)
        self.canvas=tk.Canvas(shell,background='#ffffff',highlightthickness=0,borderwidth=0)
        self.canvas.grid(row=0,column=0,sticky='nsew')
        self.scrollbar=ttk.Scrollbar(shell,orient='vertical',command=self.canvas.yview)
        self.scrollbar.grid(row=0,column=1,sticky='ns');self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.frame=ttk.Frame(self.canvas,padding=(24,12));self.frame.columnconfigure(0,weight=1)
        self.canvas_item=self.canvas.create_window((0,0),window=self.frame,anchor='nw')
        self.canvas.bind('<Configure>',self.resize_canvas);self.frame.bind('<Configure>',self.update_scroll)
        self.canvas.bind('<Enter>',lambda _:self.bind_wheel(True));self.canvas.bind('<Leave>',lambda _:self.bind_wheel(False))
        self.labels=[];self.row_label_widgets=[]
        heading=ttk.Frame(self.frame);heading.grid(row=0,column=0,sticky='ew',pady=(0,6));heading.columnconfigure(0,weight=1)
        ttk.Label(heading,text=NAME,style='Title.TLabel').grid(row=0,column=0,sticky='w')
        language_area=ttk.Frame(heading);language_area.grid(row=0,column=1,sticky='e',padx=(12,0))
        language_area.columnconfigure(0,minsize=210)
        self.language_label=ttk.Label(language_area,text='语言 / Language',style='Muted.TLabel')
        self.language_label.grid(row=0,column=0,sticky='w',pady=(0,2))
        self.languages=OptionButtons(language_area,self.language,('zh','en'),self.language_changed)
        self.languages.grid(row=1,column=0,sticky='ew')
        self.language_button=self.languages
        self.subtitle=ttk.Label(heading,style='Muted.TLabel');self.bind_text(self.subtitle,'subtitle')
        form=ttk.Frame(self.frame);form.grid(row=1,column=0,sticky='ew',pady=(0,8));form.columnconfigure(1,weight=1)
        self.source_entry=ttk.Entry(form,textvariable=self.source,state='readonly');self.source_entry.grid(row=0,column=1,sticky='ew')
        self.choose_button=ttk.Button(form,command=self.choose,style='Input.TButton',width=11);self.choose_button.grid(row=0,column=0,padx=(0,10));self.bind_text(self.choose_button,'browse')
        self.detail=ttk.Label(form,style='Muted.TLabel',wraplength=650);self.detail.grid(row=1,column=0,columnspan=2,sticky='w',pady=(7,0))
        self.output_label=ttk.Label(form,style='Muted.TLabel',wraplength=650)
        self.content_row=ttk.Frame(self.frame,padding=(14,0));self.content_row.grid(row=2,column=0,sticky='ew',pady=(4,10));self.content_row.columnconfigure(1,weight=1)
        self.row_label(self.content_row,'content')
        self.mode=OptionButtons(self.content_row,self.content,('av','video','audio'),self.mode_changed);self.mode.grid(row=0,column=1,sticky='ew')
        self.video_title=ttk.Label(self.frame,style='Section.TLabel',width=7);self.bind_text(self.video_title,'video_section')
        self.video_frame=ttk.LabelFrame(self.frame,labelwidget=self.video_title,style='Group.TLabelframe',padding=(14,8))
        self.video_frame.grid(row=3,column=0,sticky='ew',pady=(0,10));self.video_frame.columnconfigure(1,weight=1)
        self.row_label(self.video_frame,'resolution',0)
        self.sizes=OptionButtons(self.video_frame,self.resolution,('160x90','128x72','96x54'));self.sizes.grid(row=0,column=1,sticky='ew')
        self.row_label(self.video_frame,'color',1)
        self.colors=OptionButtons(self.video_frame,self.color,tuple(PROFILE['video_encodings']));self.colors.grid(row=1,column=1,sticky='ew',pady=(5,0))
        self.video_note=ttk.Label(self.video_frame,style='Muted.TLabel',wraplength=640);self.video_note.grid(row=2,column=0,columnspan=2,sticky='w',pady=(7,1));self.bind_text(self.video_note,'video_hint')
        self.audio_title=ttk.Label(self.frame,style='Section.TLabel',width=7);self.bind_text(self.audio_title,'audio_section')
        self.audio_frame=ttk.LabelFrame(self.frame,labelwidget=self.audio_title,style='Group.TLabelframe',padding=(14,8))
        self.audio_frame.grid(row=4,column=0,sticky='ew',pady=(0,12));self.audio_frame.columnconfigure(1,weight=1)
        self.row_label(self.audio_frame,'quality',0)
        self.qualities=OptionButtons(self.audio_frame,self.quality,('high','fast'));self.qualities.grid(row=0,column=1,sticky='ew')
        self.row_label(self.audio_frame,'acceleration',1)
        self.devices=OptionButtons(self.audio_frame,self.device,('cuda','cpu'));self.devices.grid(row=1,column=1,sticky='ew',pady=(5,0))
        self.audio_note=ttk.Label(self.audio_frame,style='Muted.TLabel',wraplength=640);self.audio_note.grid(row=2,column=0,columnspan=2,sticky='w',pady=(7,1));self.bind_text(self.audio_note,'audio_hint')
        row=ttk.Frame(self.frame);row.grid(row=5,column=0,sticky='ew',pady=(2,9));row.columnconfigure(2,weight=1)
        self.generate=ttk.Button(row,command=self.start,style='Primary.TButton',width=18);self.generate.grid(row=0,column=0);self.bind_text(self.generate,'generate')
        self.stop_button=ttk.Button(row,command=self.stop,state='disabled',width=8);self.stop_button.grid(row=0,column=1,padx=(8,0));self.bind_text(self.stop_button,'stop')
        self.elapsed=ttk.Label(row,style='Muted.TLabel');self.elapsed.grid(row=0,column=2,sticky='e')
        self.progress=MinimalProgress(self.frame);self.progress.grid(row=6,column=0,sticky='ew')
        eta_row=ttk.Frame(self.frame);self.eta_row=eta_row;eta_row.grid(row=7,column=0,sticky='ew',pady=(7,4));eta_row.columnconfigure(0,weight=1)
        self.eta=ttk.Label(eta_row,style='Time.TLabel');self.eta.grid(row=0,column=0,sticky='w')
        self.progress_label=ttk.Label(eta_row,style='Muted.TLabel');self.progress_label.grid(row=0,column=1,sticky='e',padx=(6,0))
        self.remaining=ttk.Label(self.frame,style='Muted.TLabel',wraplength=640);self.remaining.grid(row=8,column=0,sticky='w',pady=(0,5))
        self.status=ttk.Label(self.frame,style='Status.TLabel',wraplength=650);self.status.grid(row=9,column=0,sticky='ew',pady=(3,5))
        self.resources=ttk.Label(self.frame,style='Muted.TLabel',wraplength=650);self.resources.grid(row=10,column=0,sticky='ew',pady=(0,4))
        self.fix_button=ttk.Button(self.frame,command=self.repair);self.fix_button.grid(row=11,column=0,sticky='w',pady=(0,5));self.bind_text(self.fix_button,'fix');self.fix_button.grid_remove()
        footer=ttk.Frame(self.frame);footer.grid(row=12,column=0,sticky='ew',pady=(8,0));footer.columnconfigure(2,weight=1)
        self.open_button=ttk.Button(footer,command=self.open_result,width=20);self.open_button.grid(row=0,column=0);self.bind_text(self.open_button,'locate')
        self.copy_button=ttk.Button(footer,command=self.copy_blueprint,state='disabled',width=16);self.copy_button.grid(row=0,column=1,padx=(8,0));self.bind_text(self.copy_button,'copy')
        self.details_button=ttk.Button(footer,command=self.show_details,width=7);self.details_button.grid(row=0,column=3,sticky='e');self.bind_text(self.details_button,'details')
        self.controls=(self.mode,self.sizes,self.colors,self.qualities,self.devices)
        self.label_column_pixels=max(self.ui_fonts['body'].measure(translate(key,language))
            for key in ('content','resolution','color','quality','acceleration')for language in ('zh','en'))+14
        for parent in (self.content_row,self.video_frame,self.audio_frame):parent.columnconfigure(0,minsize=self.label_column_pixels)
        self.mode_changed();self.localize();self.root.protocol('WM_DELETE_WINDOW',self.close)
        self.root.bind('<Destroy>',self.on_destroy,add='+')
        self.poll_id=self.root.after(120,self.poll)
        if auto_check:self.environment_timer=self.root.after(350,self.check_environment)

    def t(self,key,**values):return translate(key,self.language.get(),**values)
    def bind_text(self,widget,key):self.labels.append((widget,key))
    def row_label(self,parent,key,row=0):
        label=ttk.Label(parent);label.grid(row=row,column=0,sticky='w',padx=(0,8));self.bind_text(label,key);self.row_label_widgets.append(label)

    def localize(self):
        self.root.title(NAME+' · '+VERSION)
        for widget,key in self.labels:widget.configure(text=self.t(key))
        self.languages.localize(self.language.get())
        for group in self.controls:
            group.localize(self.language.get())
        # Resolutions are literal identifiers rather than translatable strings.
        self.render_detail();self.render_output();self.render_status();self.render_resources();self.render_time()

    def toggle_language(self):
        self.language.set('en' if self.language.get()=='zh' else 'zh');self.language_changed()

    def language_changed(self):
        self.localize()
        try:
            path=preferences_path();path.parent.mkdir(parents=True,exist_ok=True)
            path.write_text(json.dumps({'language':self.language.get()}),encoding='utf8')
        except OSError:pass

    def resize_canvas(self,event):
        self.canvas.itemconfigure(self.canvas_item,width=max(1,event.width))
        wrap=max(360,event.width-70)
        for widget in (self.subtitle,self.detail,self.output_label,self.status,self.resources,self.remaining):widget.configure(wraplength=wrap)
        for widget in (self.video_note,self.audio_note):widget.configure(wraplength=max(360,event.width-100))
        self.eta.configure(wraplength=max(240,event.width-210))
        self.update_scroll()

    def update_scroll(self,_=None):
        self.canvas.configure(scrollregion=self.canvas.bbox('all'))
        bbox=self.canvas.bbox('all')
        if bbox and bbox[3]>self.canvas.winfo_height()+2:self.scrollbar.grid()
        else:self.scrollbar.grid_remove();self.canvas.yview_moveto(0)

    def bind_wheel(self,enabled):
        if enabled:self.root.bind_all('<MouseWheel>',self.on_wheel)
        elif self._wheel_active:self.root.unbind_all('<MouseWheel>')
        self._wheel_active=enabled

    def on_wheel(self,event):
        bbox=self.canvas.bbox('all')
        if bbox and bbox[3]>self.canvas.winfo_height():self.canvas.yview_scroll(int(-event.delta/120),'units')

    def update_notes(self,_=None):self.localize()
    def mode_changed(self,_=None):
        for frame,show in zip((self.video_frame,self.audio_frame),visible_sections(self.content.get())):
            frame.grid() if show else frame.grid_remove()
        self.update_scroll()

    def render_detail(self):
        if self.info:
            kind='av' if self.info.video and self.info.audio else 'video' if self.info.video else 'audio'
            self.detail.configure(text=f'{self.info.duration:.2f} s · '+self.t(kind))
        else:self.detail.configure(text=self.t('file_hint'))
    def render_output(self):self.output_label.configure(text=str(self.output.get()) if self.output.get() else '')
    def set_status(self,key,**values):self.status_key=key;self.status_values=values;self.render_status()
    def render_status(self):
        values=dict(self.status_values)
        if self.status_key=='done' and self.done_seconds is not None:values['time']=human_duration(self.done_seconds,self.language.get())
        self.status.configure(text=self.t(self.status_key,**values))
    def render_resources(self):
        text=resource_summary(*self.resource_report,language=self.language.get()) if self.resource_report else ''
        risk=(self.resource_report[0].get('video_preflight_risk') if self.resource_report[1]
              else self.resource_report[0].get('resource_risk')) if self.resource_report else None
        is_warning=bool(risk and risk.get('level')=='warning')
        if is_warning:text += '\n'+self.t('risk')
        self.resources.configure(foreground='#b42318' if is_warning else '#68717b')
        self.resources.configure(text=text)
        self.resources.grid() if text else self.resources.grid_remove()
    def render_time(self):
        self.eta_row.grid() if self.busy and self.job_action=='convert' else self.eta_row.grid_remove()
        elapsed=(time.monotonic()-self.started_at if self.busy else self.finished_elapsed) if self.started_at else 0
        elapsed=elapsed or 0
        self.elapsed.configure(text=self.t('elapsed',time=human_duration(elapsed,self.language.get())) if self.started_at else '')
        if self.eta_range and self.busy and self.job_action=='convert':
            estimate=max(0.,sum(self.eta_range)/2-max(0.,time.monotonic()-(self.eta_received or time.monotonic())))
            self.eta.configure(text=self.t('remaining_eta',time=human_duration(estimate,self.language.get())))
            self.remaining.configure(text=self.t('estimate_hint'))
            self.remaining.grid()
        else:
            self.eta.configure(text=self.t('unknown_eta') if self.busy and self.job_action=='convert' else '')
            self.remaining.grid_remove()
        self.progress_label.configure(text=self.t('estimated_progress',percent=f'{self.progress_value*100:.0f}') if self.busy and self.job_action=='convert' else ('100%' if self.last_blueprint else ''))

    def append_log(self,text):
        self.log_lines.append(time.strftime('%H:%M:%S')+'  '+str(text))
        if len(self.log_lines)>800:self.log_lines=self.log_lines[-650:]
        if self.log_box is not None and self.log_box.winfo_exists():
            self.log_box.configure(state='normal');self.log_box.insert('end',self.log_lines[-1]+'\n');self.log_box.see('end');self.log_box.configure(state='disabled')

    def set_busy(self,busy):
        if self.busy and not busy and self.started_at:self.finished_elapsed=time.monotonic()-self.started_at
        self.busy=busy
        for group in self.controls:group.set_enabled(not busy)
        if self.info:self.mode.set_enabled(not busy,compatible_contents(self.info))
        self.choose_button.configure(state='disabled' if busy else 'normal')
        self.generate.configure(state='disabled' if busy else 'normal')
        self.stop_button.configure(state='normal' if busy else 'disabled')
        self.copy_button.configure(state='normal' if not busy and self.last_blueprint else 'disabled')
        self.render_time()

    def launch_job(self,request):
        if self.busy:return
        try:
            request=dict(request,language=self.language.get())
            self.job=self.job_factory(request,self.events.put).start();self.job_action=request.get('action','convert')
            self.last_log=self.job.log_file;self.started_at=time.monotonic();self.notices.clear()
            self.finished_elapsed=None;self.total_estimate=None;self.total_estimate_received=None
            self.eta_range=None;self.eta_received=None;self.progress_value=0;self.progress.configure(value=0)
            self.set_busy(True);self.set_status('probing' if self.job_action=='probe' else 'checking')
        except Exception as exc:
            self.set_busy(False);self.append_log(str(exc));self.set_status('error_hint')
            messagebox.showerror(self.t('error'),self.t('error_hint'),parent=self.root)

    def choose(self):
        path=filedialog.askopenfilename(parent=self.root,title=self.t('choose_media'),filetypes=[(self.t('media_types'),'*.mp4 *.mkv *.mov *.avi *.webm *.mp3 *.wav *.flac *.ogg *.m4a *.aac'),(self.t('all_files'),'*.*')])
        if path:
            self.source.set(path);self.output.set(str(Path(path).parent));self.info=None
            self.render_output();self.launch_job(dict(action='probe',input_file=path))

    def check_environment(self):
        if self.environment_job and not self.environment_job.finished.is_set():return
        try:
            def callback(event):self.events.put(dict(event,channel='environment'))
            self.environment_job=self.job_factory(dict(action='environment',language=self.language.get()),callback).start()
        except Exception as exc:self.append_log(str(exc));self.fix_button.grid()

    def start(self):
        if self.busy:return
        if not Path(self.source.get()).is_file():messagebox.showinfo(self.t('notice'),self.t('select_file'),parent=self.root);return
        self.output.set(str(Path(self.source.get()).parent));self.render_output()
        self.last_blueprint=None;self.last_result=None;self.resource_report=None;self.render_resources()
        self.pending_time_estimate=None
        if self.content.get()!='video' and self.quality.get()=='high' and self.info and self.info.audio:
            # Historical cold CPU runs suggest roughly 25x media duration.
            self.pending_time_estimate=self.info.duration*25
        self.pending_conversion=dict(action='convert',input_file=self.source.get(),output_dir=self.output.get(),export_txt=True,
            content=self.content.get(),resolution=self.resolution.get(),color=self.color.get(),audio_quality=self.quality.get(),audio_device=self.device.get(),risk_confirmed=True)
        self.active_conversion_request=self.pending_conversion
        if self.content.get()!='video':
            self.launch_job(dict(action='device_preflight',audio_device=self.device.get()))
        else:
            self.launch_resource_preflight()

    def launch_resource_preflight(self):
        request=self.pending_conversion
        if not request:return
        self.launch_job(dict(action='preflight',input_file=request['input_file'],content=request['content'],
            resolution=request['resolution'],color=request['color']))

    def cancel_pending_conversion(self):
        self.pending_conversion=None;self.active_conversion_request=None
        self.set_status('idle');self.started_at=None;self.progress.configure(value=0);self.render_time()

    def device_unavailable_dialog(self,detail):
        window=tk.Toplevel(self.root);window.title(self.t('gpu_unavailable_title'));window.transient(self.root);window.grab_set()
        window.resizable(True,False);window.configure(background='#ffffff')
        shell=ttk.Frame(window,padding=20);shell.pack(fill='both',expand=True)
        ttk.Label(shell,text=self.t('gpu_unavailable_title'),font='FMPSection',foreground='#262c33',wraplength=480).grid(row=0,column=0,sticky='w')
        body=self.t('gpu_unavailable_body',reason=detail)
        ttk.Label(shell,text=body,wraplength=500,justify='left').grid(row=1,column=0,sticky='w',pady=(12,16))
        controls=ttk.Frame(shell);controls.grid(row=2,column=0,sticky='e')
        result={'cpu':False}
        def finish(value):
            result['cpu']=value
            try:window.grab_release()
            except tk.TclError:pass
            window.destroy()
        ttk.Button(controls,text=self.t('cancel'),command=lambda:finish(False)).pack(side='right')
        ttk.Button(controls,text=self.t('switch_to_cpu'),command=lambda:finish(True),style='Primary.TButton').pack(side='right',padx=(0,8))
        window.protocol('WM_DELETE_WINDOW',lambda:finish(False))
        window.update_idletasks()
        x=self.root.winfo_rootx()+(self.root.winfo_width()-window.winfo_width())//2
        y=self.root.winfo_rooty()+(self.root.winfo_height()-window.winfo_height())//2
        window.geometry(f'+{max(0,x)}+{max(0,y)}')
        self.root.wait_window(window)
        return result['cpu']

    def apply_progress(self,event):
        fraction=event.get('overall_fraction')
        if fraction is not None:
            self.progress_value=max(self.progress_value,min(.99,max(0.,float(fraction))))
            self.progress.configure(value=self.progress_value*100)
        eta=event.get('eta_seconds_range')
        if event.get('stage')!=self.eta_stage:
            self.eta_range=None;self.eta_stage=event.get('stage')
        if eta is not None:
            # Show one rolling estimate. A range made from generic multipliers
            # looked more precise than the measured data justified.
            midpoint=max(0.,sum(float(value) for value in eta)/2)
            self.eta_range=[midpoint,midpoint];self.eta_scope=event.get('eta_scope','stage');self.eta_received=time.monotonic()
        stage=event.get('stage')
        mapping={'environment':'checking','picture':'preparing','audio_baseline':'fitting','audio_vocal':'vocal','audio_fast':'fitting','audio_export':'exporting','txt_export':'export_txt','decode':'preparing','prepare':'preparing','separation':'separating','baseline':'fitting','fit':'fitting','quality':'quality_stage','vocal-refine':'vocal','vocal_refinement':'vocal','blueprint':'building','export':'exporting','export_txt':'export_txt','seed':'seed','quality_stage':'quality_stage','budget128':'budget128','calm_hq':'calm_hq','calm176':'calm176','k3':'k3','vocal':'vocal','building':'building','preparing':'preparing','fitting':'fitting','separating':'separating','exporting':'exporting','checking':'checking'}
        if stage:self.set_status(mapping.get(stage,'fitting'))
        if event.get('message_key')=='progress.audio_seed':self.set_status('seed')
        if event.get('message_key')=='progress.optimizing':
            step=event.get('message_args',{}).get('step')
            if step:self.set_status(mapping.get(step,'fitting'))
        self.render_time()

    def handle_event(self,event):
        kind=event['kind'];text=event.get('message','')
        if text:self.append_log(text)
        if event.get('channel')=='environment':
            if kind=='done':
                self.environment_report=event['report'];report=self.environment_report
                missing=not report.get('ffmpeg') or not report.get('game_data') or not (report.get('separator')or{}).get('available')
                self.fix_button.grid() if missing else self.fix_button.grid_remove()
                self.append_log(json.dumps(report,ensure_ascii=False,indent=2))
            elif kind=='error':self.fix_button.grid()
            return
        if event.get('log_file'):self.last_log=Path(event['log_file'])
        if kind in ('progress','detail','device','started'):self.apply_progress(event)
        if kind=='prepared':
            self.set_status('fitting' if self.content.get()!='video' else 'building')
            self.apply_progress(event)
            self.progress_value=max(self.progress_value,.18);self.progress.configure(value=self.progress_value*100)
        if kind=='risk_gate':
            report=event.get('report') or {};metrics=report.get('metrics') or {}
            detail=self.t('rom_warning_short',size=f'{metrics.get("txt_bytes",0)/1e6:.0f}')
            accepted=self.risk_dialog(self.t('rom_risk_title'),detail)
            if accepted:
                Path(event['confirmation_file']).touch()
            else:
                self.stop_button.configure(state='disabled')
                self.set_status('stopping')
                if self.job:self.job.cancel()
        if kind=='warning':
            self.notices.add(text);self.resources.configure(text=self.t('risk'))
        if kind not in ('done','error','cancelled'):return
        self.set_busy(False)
        if kind=='done':
            action=event.get('action',self.job_action)
            if action=='probe':
                self.info=MediaInfo(**event['report']);allowed=compatible_contents(self.info)
                if self.content.get() not in allowed:self.content.set(allowed[0])
                self.mode.set_enabled(True,allowed);self.mode_changed();self.render_detail();self.set_status('idle')
                self.progress.configure(value=0);self.started_at=None
            elif action=='device_preflight':
                report=event.get('report') or {}
                if not report.get('available'):
                    if self.device_unavailable_dialog(report.get('reason','')):
                        self.device.set('cpu')
                        if self.pending_conversion:self.pending_conversion['audio_device']='cpu'
                        self.active_conversion_request=self.pending_conversion
                        self.launch_resource_preflight()
                    else:self.cancel_pending_conversion()
                else:self.launch_resource_preflight()
                return
            elif action=='environment':return
            elif action=='preflight':
                report=event.get('report') or {};risk=report.get('risk') or {}
                warnings=[]
                if risk.get('level')=='warning':
                    size=(risk.get('metrics') or {}).get('txt_bytes',0)/1e6
                    warnings.append(self.t('rom_warning_short',size=f'{size:.0f}'))
                estimate=self.pending_time_estimate
                if estimate is not None and estimate>=3600:
                    warnings.append(self.t('time_warning_short',time=compact_duration(estimate,self.language.get())))
                if warnings and not self.risk_dialog(self.t('generation_risk_title'),'\n'.join(warnings)):
                    self.cancel_pending_conversion();return
                request=self.pending_conversion;self.pending_conversion=None
                if request:self.launch_job(request)
                return
            else:
                self.last_blueprint=Path(event['blueprint']);self.last_result=self.last_blueprint.parent
                self.resource_report=(event['report'],False);self.render_resources()
                self.progress_value=1.;self.progress.configure(value=100);self.copy_button.configure(state='normal')
                self.done_seconds=event.get('elapsed_seconds',0)
                self.set_status('done',time=human_duration(self.done_seconds,self.language.get()))
                self.output.set(str(self.last_result));self.render_output()
                self.active_conversion_request=None
        elif kind=='error':
            if event.get('error_code')=='audio_device_unavailable' and self.active_conversion_request:
                request=self.active_conversion_request
                if self.device_unavailable_dialog(event.get('detail',text)):
                    request=dict(request,audio_device='cpu')
                    self.device.set('cpu');self.active_conversion_request=request
                    self.launch_job(request)
                else:self.cancel_pending_conversion()
                return
            self.set_status('error_hint')
            if self.environment_report is None or not (self.environment_report.get('separator')or{}).get('available'):self.fix_button.grid()
            messagebox.showerror(self.t('error'),self.t('error_hint'),parent=self.root)
        else:
            self.pending_conversion=None;self.active_conversion_request=None
            self.set_status('cancelled')
        self.render_time()

    def risk_dialog(self,title,body):
        window=tk.Toplevel(self.root);window.title(title);window.transient(self.root);window.grab_set()
        window.resizable(True,False);window.configure(background='#ffffff')
        shell=ttk.Frame(window,padding=20);shell.pack(fill='both',expand=True)
        ttk.Label(shell,text=title,font='FMPSection',foreground='#262c33',wraplength=480).grid(row=0,column=0,sticky='w')
        ttk.Label(shell,text=body,wraplength=500,justify='left').grid(row=1,column=0,sticky='w',pady=(12,16))
        controls=ttk.Frame(shell);controls.grid(row=2,column=0,sticky='e')
        result={'continue':False}
        def finish(value):
            result['continue']=value
            try:window.grab_release()
            except tk.TclError:pass
            window.destroy()
        ttk.Button(controls,text=self.t('cancel'),command=lambda:finish(False)).pack(side='right')
        ttk.Button(controls,text=self.t('continue_anyway'),command=lambda:finish(True),style='Primary.TButton').pack(side='right',padx=(0,8))
        window.protocol('WM_DELETE_WINDOW',lambda:finish(False))
        window.update_idletasks()
        x=self.root.winfo_rootx()+(self.root.winfo_width()-window.winfo_width())//2
        y=self.root.winfo_rooty()+(self.root.winfo_height()-window.winfo_height())//2
        window.geometry(f'+{max(0,x)}+{max(0,y)}')
        self.root.wait_window(window)
        return result['continue']

    def poll(self):
        try:
            while True:self.handle_event(self.events.get_nowait())
        except queue.Empty:pass
        if self.busy:self.render_time()
        self.poll_id=self.root.after(120,self.poll)

    def on_destroy(self,event):
        if event.widget!=self.root:return
        for timer in (self.poll_id,self.environment_timer):
            if timer:
                try:self.root.after_cancel(timer)
                except tk.TclError:pass

    def stop(self,confirm=True):
        if self.job and self.busy:
            if confirm and not messagebox.askyesno(self.t('stop_title'),self.t('stop_confirm'),parent=self.root):return
            self.stop_button.configure(state='disabled');self.set_status('stopping')
            import threading
            threading.Thread(target=self.job.cancel,daemon=True).start()

    def open_result(self):
        target=self.last_result or (Path(self.output.get()) if self.output.get() else None)
        if target and target.exists():open_local(target)
    def open_log(self):
        if self.last_log and self.last_log.is_file():open_local(self.last_log)
    def copy_blueprint(self):
        if not self.last_blueprint:return
        size=self.last_blueprint.stat().st_size
        if size>100_000_000 and not messagebox.askyesno(self.t('notice'),self.t('copy_large',size=f'{size/1e6:.1f}'),parent=self.root):return
        try:
            self.root.clipboard_clear();self.root.clipboard_append(self.last_blueprint.read_text(encoding='utf8'));self.set_status('copied')
        except (OSError,tk.TclError) as exc:self.append_log(str(exc));messagebox.showerror(self.t('error'),str(exc),parent=self.root)

    def show_details(self):
        if self.details_window is not None and self.details_window.winfo_exists():self.details_window.lift();return
        window=tk.Toplevel(self.root);self.details_window=window;window.title(self.t('diagnostics'));window.geometry('740x430');window.minsize(480,280)
        panel=ttk.Frame(window,padding=12);panel.pack(fill='both',expand=True)
        ttk.Label(panel,text=self.t('technical_logs'),wraplength=680).pack(anchor='w',pady=(0,8))
        self.log_box=ScrolledText(panel,state='normal',wrap='word',font=('Consolas',9));self.log_box.pack(fill='both',expand=True)
        self.log_box.insert('end','\n'.join(self.log_lines)+'\n');self.log_box.configure(state='disabled')
        ttk.Button(panel,text=self.t('open_log'),command=self.open_log).pack(side='left',pady=(8,0))
        ttk.Button(panel,text=self.t('fix'),command=self.repair).pack(side='right',pady=(8,0))

    def repair(self):
        try:current=read_config()
        except (OSError,ValueError):current={}
        window=tk.Toplevel(self.root);window.title(self.t('fix'));window.transient(self.root)
        panel=ttk.Frame(window,padding=14);panel.pack(fill='both',expand=True);panel.columnconfigure(1,weight=1)
        ttk.Label(panel,text=self.t('repair_info'),wraplength=620).grid(row=0,column=0,columnspan=3,sticky='w',pady=(0,10))
        values={}
        for row,key in enumerate(('python','separator_python','ffmpeg','game_data'),1):
            values[key]=tk.StringVar(value=current.get(key,''));ttk.Label(panel,text=self.t(key)).grid(row=row,column=0,sticky='w',padx=(0,8),pady=4)
            ttk.Entry(panel,textvariable=values[key],width=54).grid(row=row,column=1,sticky='ew')
            def choose_path(k=key):
                path=filedialog.askdirectory(parent=window) if k=='game_data' else filedialog.askopenfilename(parent=window)
                if path:values[k].set(path)
            ttk.Button(panel,text='…',command=choose_path,width=3).grid(row=row,column=2,padx=(6,0))
        def save():
            try:save_config({k:v.get().strip() for k,v in values.items()})
            except (ValueError,OSError) as exc:self.append_log(str(exc));messagebox.showerror(self.t('error'),str(exc),parent=window);return
            window.destroy();self.check_environment()
        ttk.Button(panel,text=self.t('save_check'),command=save).grid(row=5,column=1,sticky='e',pady=(10,0))

    def close(self):
        if self.busy:
            if not messagebox.askyesno(self.t('stop_title'),self.t('stop_confirm'),parent=self.root):return
            if self.job:self.job.cancel()
        if self.environment_job and not self.environment_job.finished.is_set():self.environment_job.cancel()
        self.bind_wheel(False);self.root.destroy()


def launch():
    root=tk.Tk();app=ConverterApp(root);root.factouh_app=app;root.mainloop();return app
