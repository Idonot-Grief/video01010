import sys, os, math, wave, tempfile, shutil, subprocess
from pathlib import Path
from PyQt5.QtWidgets import *
from PyQt5.QtCore import *
from PIL import Image, ImageOps

# ------------------------
# Constants
# ------------------------
class DEFAULTS:
    width = 32
    height = 32
    num_channels = 1
    sample_bytes = 1
    sample_rate = 48000
    target_fps = 60

# ------------------------
# BinaryWaterfall
# ------------------------
class BinaryWaterfall:
    def __init__(self, filename, width=DEFAULTS.width, height=DEFAULTS.height,
                 flip_h=False, flip_v=False, target_fps=DEFAULTS.target_fps):
        self.temp_dir = tempfile.mkdtemp()
        self.filename = filename
        self.width = width
        self.height = height
        self.flip_h = flip_h
        self.flip_v = flip_v
        self.target_fps = target_fps

        self.file = open(filename, "rb")
        self.file.seek(0, os.SEEK_END)
        self.total_bytes = self.file.tell()
        self.file.seek(0)

        self.audio_filename = os.path.join(self.temp_dir, "audio.wav")
        self.compute_audio()

    def __del__(self):
        self.cleanup()

    def compute_audio(self):
        with wave.open(self.audio_filename, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(1)
            wf.setframerate(48000)
            self.file.seek(0)
            for chunk in iter(lambda: self.file.read(4096), b""):
                wf.writeframesraw(chunk)
        self.audio_length_ms = int(self.total_bytes / 48000 * 1000)

    def get_frame_image(self, ms):
        pos = int(ms / self.audio_length_ms * self.total_bytes)
        self.file.seek(pos)
        frame_bytes = self.file.read(self.width * self.height * 3)
        if len(frame_bytes) < self.width * self.height * 3:
            frame_bytes += b"\x00" * (self.width * self.height * 3 - len(frame_bytes))
        img = Image.frombytes("RGB", (self.width, self.height), frame_bytes)
        if self.flip_h:
            img = ImageOps.mirror(img)
        if self.flip_v:
            img = ImageOps.flip(img)
        return img

    def export_mp4(self, output_file, upscale_size=1080, progress_callback=None):
        audio_length_s = self.audio_length_ms / 1000
        total_frames = max(1, int(math.ceil(audio_length_s * self.target_fps)))
        fps = total_frames / audio_length_s
        frames_dir = os.path.join(self.temp_dir, "frames")
        os.makedirs(frames_dir, exist_ok=True)

        for i in range(total_frames):
            ms = i / total_frames * self.audio_length_ms
            img = self.get_frame_image(ms)
            # Pixel-perfect upscale
            img = img.resize((upscale_size, upscale_size), resample=Image.NEAREST)
            img.save(os.path.join(frames_dir, f"frame_{i:06d}.png"))
            if progress_callback:
                progress_callback(int(i / total_frames * 100))

        # FFmpeg merge
        ffmpeg_cmd = [
            "ffmpeg", "-y", "-r", f"{fps:.6f}",
            "-i", os.path.join(frames_dir, "frame_%06d.png"),
            "-i", self.audio_filename,
            "-c:v", "libx264",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            "-shortest",
            output_file
        ]
        subprocess.run(ffmpeg_cmd, check=True)
        shutil.rmtree(frames_dir, ignore_errors=True)

    def cleanup(self):
        try: self.file.close()
        except: pass
        shutil.rmtree(self.temp_dir, ignore_errors=True)

# ------------------------
# GUI
# ------------------------
class ExportThread(QThread):
    progress = pyqtSignal(int)
    finished = pyqtSignal(str)
    def __init__(self, input_file, output_file, flip_h, flip_v, upscale, fps):
        super().__init__()
        self.input_file = input_file
        self.output_file = output_file
        self.flip_h = flip_h
        self.flip_v = flip_v
        self.upscale = upscale
        self.fps = fps

    def run(self):
        try:
            bw = BinaryWaterfall(self.input_file, flip_h=self.flip_h, flip_v=self.flip_v, target_fps=self.fps)
            bw.export_mp4(self.output_file, upscale_size=self.upscale, progress_callback=lambda p: self.progress.emit(p))
            bw.cleanup()
            self.finished.emit(self.output_file)
        except Exception as e:
            self.finished.emit(f"ERROR: {str(e)}")

class App(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Binary → MP4 Exporter")
        self.setFixedSize(500, 400)
        layout = QVBoxLayout()

        self.input_line = QLineEdit()
        input_btn = QPushButton("Select Input File")
        input_btn.clicked.connect(self.select_input)
        layout.addWidget(QLabel("Input File:"))
        layout.addWidget(self.input_line)
        layout.addWidget(input_btn)

        self.output_line = QLineEdit()
        output_btn = QPushButton("Select Output File")
        output_btn.clicked.connect(self.select_output)
        layout.addWidget(QLabel("Output MP4:"))
        layout.addWidget(self.output_line)
        layout.addWidget(output_btn)

        flip_layout = QHBoxLayout()
        self.flip_h_cb = QCheckBox("Flip Horizontally")
        self.flip_v_cb = QCheckBox("Flip Vertically")
        flip_layout.addWidget(self.flip_h_cb)
        flip_layout.addWidget(self.flip_v_cb)
        layout.addLayout(flip_layout)

        upscale_layout = QHBoxLayout()
        self.upscale_spin = QSpinBox()
        self.upscale_spin.setRange(32, 4096)
        self.upscale_spin.setValue(1080)
        upscale_layout.addWidget(QLabel("Upscale Resolution:"))
        upscale_layout.addWidget(self.upscale_spin)
        layout.addLayout(upscale_layout)

        fps_layout = QHBoxLayout()
        self.fps_spin = QSpinBox()
        self.fps_spin.setRange(1, 240)
        self.fps_spin.setValue(60)
        fps_layout.addWidget(QLabel("Target FPS:"))
        fps_layout.addWidget(self.fps_spin)
        layout.addLayout(fps_layout)

        self.export_btn = QPushButton("Export MP4")
        self.export_btn.clicked.connect(self.start_export)
        layout.addWidget(self.export_btn)

        self.progress = QProgressBar()
        layout.addWidget(self.progress)

        self.setLayout(layout)

    def select_input(self):
        file, _ = QFileDialog.getOpenFileName(self, "Select Input File")
        if file: self.input_line.setText(file)

    def select_output(self):
        file, _ = QFileDialog.getSaveFileName(self, "Save MP4 File", filter="MP4 Files (*.mp4)")
        if file and not file.lower().endswith(".mp4"): file += ".mp4"
        self.output_line.setText(file)

    def start_export(self):
        input_file = self.input_line.text()
        output_file = self.output_line.text()
        flip_h = self.flip_h_cb.isChecked()
        flip_v = self.flip_v_cb.isChecked()
        upscale = self.upscale_spin.value()
        fps = self.fps_spin.value()
        if not input_file or not os.path.isfile(input_file):
            QMessageBox.warning(self, "Error", "Invalid input file.")
            return
        if not output_file:
            QMessageBox.warning(self, "Error", "Select output file.")
            return
        self.export_btn.setEnabled(False)
        self.thread = ExportThread(input_file, output_file, flip_h, flip_v, upscale, fps)
        self.thread.progress.connect(self.progress.setValue)
        self.thread.finished.connect(self.export_finished)
        self.thread.start()

    def export_finished(self, msg):
        self.export_btn.setEnabled(True)
        if msg.startswith("ERROR"):
            QMessageBox.critical(self, "Export Failed", msg)
        else:
            QMessageBox.information(self, "Export Finished", f"Saved to:\n{msg}")
            self.progress.setValue(100)

if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = App()
    window.show()
    sys.exit(app.exec_())
