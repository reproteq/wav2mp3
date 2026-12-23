"""WAV a MP3: conversor por lotes con ventana para Windows.

Requisitos: pip install lameenc soundfile numpy
"""
import os
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import lameenc
import numpy as np
import soundfile as sf

BITRATES = ("320", "256", "192", "160", "128", "96", "64")
BLOQUE = 65536  # muestras por canal en cada lectura


class Cancelado(Exception):
    pass


def ruta_libre(ruta):
    """Devuelve una ruta que no existe, para no sobrescribir nunca nada."""
    candidata, n = ruta, 1
    while candidata.exists():
        candidata = ruta.with_name(f"{ruta.stem} ({n}){ruta.suffix}")
        n += 1
    return candidata


def convertir(origen, carpeta, kbps, progreso=lambda f: None, cancelado=lambda: False):
    """Convierte un WAV a MP3 (CBR) y devuelve la ruta creada."""
    origen = Path(origen)
    carpeta = Path(carpeta) if carpeta else origen.parent
    carpeta.mkdir(parents=True, exist_ok=True)
    destino = ruta_libre(carpeta / (origen.stem + ".mp3"))
    temporal = ruta_libre(destino.with_name(destino.name + ".part"))
    try:
        with sf.SoundFile(str(origen)) as wav:
            if wav.frames == 0:
                raise ValueError("el archivo no contiene audio")
            canales = min(wav.channels, 2)
            enc = lameenc.Encoder()
            enc.set_bit_rate(kbps)
            enc.set_in_sample_rate(wav.samplerate)
            enc.set_channels(canales)
            enc.set_quality(2)  # 2 = alta calidad
            enc.silence()
            hechas = 0
            with open(temporal, "wb") as salida:
                while True:
                    if cancelado():
                        raise Cancelado
                    datos = wav.read(BLOQUE, dtype="float32", always_2d=True)
                    if not len(datos):
                        break
                    if wav.channels > 2:  # multicanal: mezcla a estéreo
                        mono = datos.mean(axis=1, keepdims=True)
                        datos = np.repeat(mono, 2, axis=1)
                    pcm = np.clip(np.rint(datos * 32768), -32768, 32767).astype("<i2")
                    salida.write(enc.encode(pcm.tobytes()))
                    hechas += len(datos)
                    progreso(hechas / wav.frames)
                salida.write(enc.flush())
        os.replace(temporal, destino)
        return destino
    finally:
        if temporal.exists():
            temporal.unlink()


def tam(n):
    return f"{n / 1048576:.1f} MB".replace(".", ",")


class App:
    def __init__(self, raiz):
        self.raiz = raiz
        self.cola = queue.Queue()
        self.parar = threading.Event()
        self.hilo = None
        raiz.title("WAV a MP3")
        raiz.geometry("760x480")
        raiz.minsize(640, 360)
        raiz.protocol("WM_DELETE_WINDOW", self.cerrar)

        marco = ttk.Frame(raiz, padding=12)
        marco.pack(fill="both", expand=True)

        barra = ttk.Frame(marco)
        barra.pack(fill="x")
        self.botones = [
            ttk.Button(barra, text="Añadir archivos…", command=self.anadir_archivos),
            ttk.Button(barra, text="Añadir carpeta…", command=self.anadir_carpeta),
            ttk.Button(barra, text="Quitar", command=self.quitar),
            ttk.Button(barra, text="Vaciar", command=self.vaciar),
        ]
        for b in self.botones:
            b.pack(side="left", padx=(0, 6))

        # La parte inferior se coloca antes para que nunca quede oculta.
        pie = ttk.Frame(marco)
        pie.pack(side="bottom", fill="x")
        self.estado = tk.StringVar(value="Añade archivos WAV para empezar.")
        ttk.Label(pie, textvariable=self.estado).pack(side="left")
        self.b_cancelar = ttk.Button(pie, text="Cancelar", command=self.parar.set,
                                     state="disabled")
        self.b_cancelar.pack(side="right")
        self.b_convertir = ttk.Button(pie, text="Convertir", command=self.iniciar)
        self.b_convertir.pack(side="right", padx=6)

        self.barra = ttk.Progressbar(marco, maximum=100)
        self.barra.pack(side="bottom", fill="x", pady=10)

        ops = ttk.Frame(marco)
        ops.pack(side="bottom", fill="x")
        ttk.Label(ops, text="Calidad (kbps):").pack(side="left")
        self.kbps = tk.StringVar(value="192")
        self.combo = ttk.Combobox(ops, textvariable=self.kbps, values=BITRATES,
                                  width=5, state="readonly")
        self.combo.pack(side="left", padx=(4, 16))
        ttk.Label(ops, text="Guardar en:").pack(side="left")
        self.destino = tk.StringVar()
        self.b_junto = ttk.Button(ops, text="Junto al WAV",
                                  command=lambda: self.poner_destino(""))
        self.b_junto.pack(side="right")
        self.b_elegir = ttk.Button(ops, text="Elegir…", command=self.elegir_destino)
        self.b_elegir.pack(side="right", padx=6)
        self.texto_destino = tk.StringVar(value="la misma carpeta que cada WAV")
        ttk.Entry(ops, textvariable=self.texto_destino, state="readonly").pack(
            side="left", fill="x", expand=True, padx=4)

        lista = ttk.Frame(marco)
        lista.pack(fill="both", expand=True, pady=10)
        self.tabla = ttk.Treeview(lista, columns=("tam", "estado"), selectmode="extended")
        self.tabla.heading("#0", text="Archivo", anchor="w")
        self.tabla.heading("tam", text="Tamaño", anchor="e")
        self.tabla.heading("estado", text="Estado", anchor="w")
        self.tabla.column("#0", width=340)
        self.tabla.column("tam", width=80, anchor="e", stretch=False)
        self.tabla.column("estado", width=260)
        scroll = ttk.Scrollbar(lista, command=self.tabla.yview)
        self.tabla.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tabla.pack(side="left", fill="both", expand=True)
        self.tabla.bind("<Delete>", lambda e: self.quitar())
        self.rutas = {}  # id de fila -> Path

    # --- Lista de archivos ---
    def ocupado(self):
        return self.hilo is not None

    def anadir(self, rutas):
        ya = set(self.rutas.values())
        for r in rutas:
            r = Path(r).resolve()
            if r in ya:
                continue
            ya.add(r)
            fila = self.tabla.insert("", "end", text=r.name,
                                     values=(tam(r.stat().st_size), "Pendiente"))
            self.rutas[fila] = r
        self.contar()

    def contar(self):
        n = len(self.rutas)
        self.estado.set(f"{n} archivo(s) en la lista." if n
                        else "Añade archivos WAV para empezar.")

    def anadir_archivos(self):
        self.anadir(filedialog.askopenfilenames(
            title="Elige archivos WAV", filetypes=[("Audio WAV", "*.wav *.wave")]))

    def anadir_carpeta(self):
        c = filedialog.askdirectory(title="Carpeta con WAV (incluye subcarpetas)")
        if c:
            wavs = sorted(p for p in Path(c).rglob("*")
                          if p.suffix.lower() in (".wav", ".wave") and p.is_file())
            self.anadir(wavs)
            if not wavs:
                messagebox.showinfo("WAV a MP3", "No hay archivos WAV en esa carpeta.")

    def quitar(self):
        if not self.ocupado():
            for fila in self.tabla.selection():
                self.tabla.delete(fila)
                del self.rutas[fila]
            self.contar()

    def vaciar(self):
        self.tabla.delete(*self.tabla.get_children())
        self.rutas.clear()
        self.barra["value"] = 0
        self.contar()

    def elegir_destino(self):
        c = filedialog.askdirectory(title="Carpeta para los MP3")
        if c:
            self.poner_destino(c)

    def poner_destino(self, c):
        self.destino.set(c)
        self.texto_destino.set(c or "la misma carpeta que cada WAV")

    # --- Conversión ---
    def iniciar(self):
        tareas = [(f, r) for f, r in self.rutas.items()
                  if not self.tabla.set(f, "estado").startswith("Listo")]
        if not tareas:
            messagebox.showinfo("WAV a MP3", "No hay archivos pendientes de convertir.")
            return
        self.parar.clear()
        self.bloquear(True)
        self.barra["value"] = 0
        self.hilo = threading.Thread(
            target=self.trabajar,
            args=(tareas, self.destino.get(), int(self.kbps.get())), daemon=True)
        self.hilo.start()
        self.raiz.after(100, self.atender)

    def trabajar(self, tareas, destino, kbps):
        """Se ejecuta en otro hilo: solo habla con la ventana mediante la cola."""
        bien = mal = 0
        for i, (fila, ruta) in enumerate(tareas):
            if self.parar.is_set():
                break
            self.cola.put(("fila", fila, "Convirtiendo…"))
            try:
                mp3 = convertir(
                    ruta, destino, kbps,
                    lambda f, i=i: self.cola.put(("total", (i + f) / len(tareas) * 100)),
                    self.parar.is_set)
                self.cola.put(("fila", fila,
                               f"Listo: {tam(mp3.stat().st_size)} ({mp3.name})"))
                bien += 1
            except Cancelado:
                self.cola.put(("fila", fila, "Cancelado"))
                break
            except Exception as e:
                self.cola.put(("fila", fila, f"Error: {e}"))
                mal += 1
            self.cola.put(("total", (i + 1) / len(tareas) * 100))
        self.cola.put(("fin", bien, mal))

    def atender(self):
        while True:
            try:
                msg = self.cola.get_nowait()
            except queue.Empty:
                break
            if msg[0] == "fila":
                self.tabla.set(msg[1], "estado", msg[2])
                self.tabla.see(msg[1])
            elif msg[0] == "total":
                self.barra["value"] = msg[1]
                self.estado.set(f"Convirtiendo… {msg[1]:.0f} %")
            else:
                self.hilo = None
                self.bloquear(False)
                texto = "Cancelado. " if self.parar.is_set() else "Terminado. "
                self.estado.set(f"{texto}{msg[1]} convertido(s), {msg[2]} con error.")
                return
        self.raiz.after(100, self.atender)

    def bloquear(self, si):
        e = "disabled" if si else "normal"
        for b in (*self.botones, self.b_convertir, self.b_elegir, self.b_junto):
            b["state"] = e
        self.combo["state"] = "disabled" if si else "readonly"
        self.b_cancelar["state"] = "normal" if si else "disabled"

    def cerrar(self):
        if self.ocupado():
            if not messagebox.askyesno("WAV a MP3", "Hay una conversión en curso. ¿Salir?"):
                return
            self.parar.set()
            if self.hilo:
                self.hilo.join(timeout=5)
        self.raiz.destroy()


if __name__ == "__main__":
    ventana = tk.Tk()
    App(ventana)
    ventana.mainloop()
