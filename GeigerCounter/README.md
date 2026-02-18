# Raspberry Pi Radiation Monitor (Geiger Counter GUI)

A fullscreen-capable graphical radiation monitoring application for Raspberry Pi, built with Python and Tkinter.  
It reads pulse data from a Geiger counter via GPIO, displays real-time radiation levels, plots a rolling history graph, tracks total dose, and allows exporting data to CSV.

---

## 📸 Features

- Real-time **Counts Per Minute (CPM)**
- Radiation rate in **µSv/hr** and **mR/hr**
- **Total accumulated dose** in µSv
- Rolling **60-minute graph** with gridlines
- Fullscreen and windowed modes (toggle with `ESC`)
- Image/logo display
- **CSV export** with save dialog and overwrite protection
- Uses **libgpiod** (modern GPIO interface)

---

## 🧰 Hardware Requirements

- Raspberry Pi (any model with GPIO headers)
- Linux-based OS (Raspberry Pi OS recommended)
- Geiger counter module with **digital pulse output**
- Pulse output connected to:
  - **GPIO pin 21**
  - Common ground with the Pi

The script uses **GPIO pin 21 by default (this can be changed in the settings)** (physical pin 40 on the Raspberry Pi header).

```
    3.3V [1]  [2]  5V
    SDA  [3]  [4]  5V
    SCL  [5]  [6]  GND
   GPIO4 [7]  [8]  GPIO14
    GND  [9] [10]  GPIO15
   GPIO17[11][12]  GPIO18
   GPIO27[13][14]  GND
   GPIO22[15][16]  GPIO23
    3.3V[17][18]  GPIO24
   GPIO10[19][20]  GND
    GPIO9[21][22]  GPIO25
   GPIO11[23][24]  GPIO8
    GND [25][26]  GPIO7
    GPIO0[27][28]  GPIO1
    GPIO5[29][30]  GND
    GPIO6[31][32]  GPIO12
   GPIO13[33][34]  GND
   GPIO19[35][36]  GPIO16
   GPIO26[37][38]  GPIO20
    GND [39][40]  GPIO21 ← DETECTOR PIN

---

## 🖥️ Software Requirements

### Operating System
- Raspberry Pi OS (Bullseye or newer recommended)
- Any Linux OS with `/dev/gpiochip*` support

Verify GPIO support:
```bash
ls /dev/gpiochip*


To run program use the following command from Terminal (ensure you are in the correct directory) - must run as superuser:
sudo python3 gui_radiation.py