# Fedora desktop-agent dependencies

Install the desktop utilities:

```bash
sudo dnf install -y xdotool pamixer brightnessctl playerctl wmctrl xclip
```

For GUI automation on Fedora GNOME Wayland, `pyautogui` may not receive input.
Log into an **Xorg** session, or install `ydotool` and configure Mark-L's native
Wayland input service:

```bash
sudo dnf install -y ydotool
bash scripts/setup_wayland_input.sh
```

The setup script requests administrator access for a udev rule that lets your
current user access `/dev/uinput`. It creates a user service for `ydotoold` and
can undo its changes with `bash scripts/setup_wayland_input.sh --remove`.

Install Python packages and the local fallback model:

```bash
python -m pip install -r requirements.txt
ollama pull qwen
ollama serve
```

Copy `config/api_keys.example.json` to `config/api_keys.json` and set your
Google AI Studio key. `core.hybrid_llm.generate_text()` always tries Gemini
Flash first, then retries the same request through `http://localhost:11434`.

`brightnessctl` can require a udev/polkit rule depending on your hardware.
The setup script only configures virtual keyboard and mouse input.
