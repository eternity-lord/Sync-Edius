"""Desktop front end for the experimental PluralEyes → EDIUS converter."""
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox
from pathlib import Path

from syncforge.importers.pluraleyes import read_pluraleyes
from syncforge.exporters.ezp import export_ezp

BG='#101115'; PANEL='#191b21'; MUTED='#969aa7'; TEXT='#f4f4f7'; ORANGE='#ff8738'

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('SyncForge | PluralEyes to EDIUS')
        self.geometry('900x690'); self.minsize(780, 610); self.configure(bg=BG)
        self.input_path=tk.StringVar(); self.output_path=tk.StringVar(); self.status=tk.StringVar(value='Ready  •  آماده تبدیل')
        self.events=queue.Queue(); self.busy=False
        self.make_ui(); self.after(100,self.poll)

    def make_ui(self):
        top=tk.Frame(self,bg=BG,padx=38,pady=22); top.pack(fill='x')
        icon=tk.Canvas(top,width=47,height=42,bg=BG,highlightthickness=0); icon.pack(side='left',padx=(0,12))
        for points,color in [((0,21,22,1,23,20),'#f66f28'),((22,1,45,21,23,20),'#faaf4c'),((0,21,23,20,22,41),'#c12e7d'),((22,41,23,20,45,21),'#29bcd3')]: icon.create_polygon(*points,fill=color,outline='')
        tk.Label(top,text='SYNCFORGE',bg=BG,fg=TEXT,font=('Segoe UI',18,'bold')).pack(side='left')
        tk.Label(top,text='PLURALEYES  /  EDIUS',bg=BG,fg=MUTED,font=('Segoe UI',9,'bold')).pack(side='right')
        line=tk.Frame(self,bg='#2c2e35',height=1);line.pack(fill='x',padx=38)
        body=tk.Frame(self,bg=BG,padx=38);body.pack(fill='both',expand=True)
        tk.Label(body,text='FROM SYNC TO STORY',bg=BG,fg=ORANGE,font=('Segoe UI',9,'bold')).pack(anchor='w',pady=(28,6))
        tk.Label(body,text='PluralEyes  →  EDIUS',bg=BG,fg=TEXT,font=('Segoe UI',27,'bold')).pack(anchor='w')
        tk.Label(body,text='Convert your synced XML into an EDIUS project  /  تبدیل خروجی سینک به پروژه ادیوس',bg=BG,fg=MUTED,font=('Segoe UI',10)).pack(anchor='w',pady=(5,22))
        panel=tk.Frame(body,bg=PANEL,padx=23,pady=20);panel.pack(fill='x')
        self.path_row(panel,'01   INPUT XML  /  فایل سینک',self.input_path,self.choose_input)
        self.path_row(panel,'02   OUTPUT PROJECT  /  محل ذخیره',self.output_path,self.choose_output)
        self.convert=tk.Button(panel,text='CONVERT TO EDIUS    →',command=self.start,bg=ORANGE,fg='#17100c',activebackground='#ffad6d',activeforeground='#17100c',relief='flat',borderwidth=0,cursor='hand2',font=('Segoe UI',11,'bold'),padx=25,pady=11)
        self.convert.pack(anchor='w',pady=(7,0))
        tk.Label(body,text='BETA  •  TESTED WORKFLOW',bg=BG,fg=ORANGE,font=('Segoe UI',9,'bold')).pack(anchor='w',pady=(22,5))
        tk.Label(body,text='59.94 fps · 1920×1080 · 48 kHz · Windows media paths · paired stereo audio\nOther formats, effects and independent mono tracks are not yet supported.',justify='left',bg=BG,fg=MUTED,font=('Segoe UI',9)).pack(anchor='w')
        foot=tk.Frame(self,bg='#15171c',padx=38,pady=13);foot.pack(fill='x',side='bottom')
        tk.Label(foot,textvariable=self.status,bg='#15171c',fg='#d2d5df',font=('Segoe UI',9)).pack(side='left')
        tk.Label(foot,text='SYNCFORGE  •  BETA',bg='#15171c',fg='#777c89',font=('Segoe UI',8,'bold')).pack(side='right')

    def path_row(self,parent,label,var,command):
        tk.Label(parent,text=label,bg=PANEL,fg='#c8cbd3',font=('Segoe UI',9,'bold')).pack(anchor='w',pady=(0,7))
        row=tk.Frame(parent,bg=PANEL);row.pack(fill='x',pady=(0,15))
        tk.Entry(row,textvariable=var,bg='#101115',fg=TEXT,insertbackground=TEXT,relief='flat',font=('Segoe UI',10)).pack(side='left',fill='x',expand=True,ipady=10,ipadx=10)
        tk.Button(row,text='BROWSE',command=command,bg='#30333c',fg=TEXT,activebackground='#414550',activeforeground=TEXT,relief='flat',font=('Segoe UI',9,'bold'),padx=17,pady=9,cursor='hand2').pack(side='right',padx=(8,0))

    def choose_input(self):
        p=filedialog.askopenfilename(title='Select PluralEyes XML',filetypes=[('XML','*.xml'),('All files','*.*')])
        if p:
            self.input_path.set(p)
            if not self.output_path.get(): self.output_path.set(str(Path(p).with_name(Path(p).stem+'_EDIUS.ezp')))
    def choose_output(self):
        p=filedialog.asksaveasfilename(title='Save EDIUS project',defaultextension='.ezp',filetypes=[('EDIUS project','*.ezp')])
        if p:self.output_path.set(p)
    def start(self):
        if self.busy:return
        inp=self.input_path.get().strip();out=self.output_path.get().strip()
        if not inp or not out: messagebox.showwarning('SyncForge','Select an XML file and an output project.');return
        if Path(inp).resolve()==Path(out).resolve(): messagebox.showerror('SyncForge','Input and output must be different files.');return
        if Path(out).suffix.lower()!='.ezp': messagebox.showerror('SyncForge','Output must have the .ezp extension.');return
        if Path(out).exists() and not messagebox.askyesno('Replace file?','The output already exists. Replace it?'):return
        self.busy=True;self.convert.config(state='disabled');self.status.set('Converting…  •  در حال تبدیل')
        threading.Thread(target=self.work,args=(inp,out),daemon=True).start()
    def work(self,inp,out):
        try:
            result=read_pluraleyes(inp); report=export_ezp(result.timeline,Path(out))
            info='\n'.join(result.warnings)
            sidecar=Path(out+'.conversion.txt')
            sidecar.write_text('SyncForge conversion notes\n\n'+info+'\n\n'+report.text(),encoding='utf-8')
            self.events.put(('ok',(out,info)))
        except Exception as e: self.events.put(('error',str(e)))
    def poll(self):
        try: kind,payload=self.events.get_nowait()
        except queue.Empty: pass
        else:
            self.busy=False;self.convert.config(state='normal')
            if kind=='ok':
                out,info=payload;self.status.set('Project created  •  پروژه ساخته شد')
                messagebox.showinfo('Conversion complete',f'Saved: {out}\n\n{info}\n\nPlease test the project in EDIUS. Conversion notes are saved next to it.')
            else:
                self.status.set('Conversion failed  •  خطا در تبدیل');messagebox.showerror('Conversion failed',payload)
        self.after(100,self.poll)


def main():
    App().mainloop()

if __name__=='__main__':main()
