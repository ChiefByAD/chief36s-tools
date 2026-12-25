# How to start Chief36S Tools

Chief36S Tools is one Python file. No installer, no exe, no virus warning.
You only need Python 3.10 or newer. It uses nothing outside Python itself.

## Step 1: Install Python (skip if you already have it)

### Windows
1. Go to https://www.python.org/downloads/
2. Download the newest Python 3 installer.
3. Run it. **Important:** tick **"Add python.exe to PATH"** at the bottom
   of the first installer screen, then click **Install Now**.
4. When it finishes, close the installer.

### macOS
1. Go to https://www.python.org/downloads/
2. Download the macOS installer and run it, or install with Homebrew:
   `brew install python-tk`

### Linux
Python is usually already installed. If the window does not open,
install Tkinter, for example on Debian/Ubuntu:
`sudo apt install python3-tk`

## Step 2: Download Chief36S Tools

1. On the GitHub page, click the green **Code** button.
2. Click **Download ZIP**.
3. Unzip the file somewhere easy, for example your Desktop or Downloads.
   You should now have a folder with `chief36s_tools.py` inside.

## Step 3: Start it

### Windows (easiest)
1. Open the folder with `chief36s_tools.py`.
2. Right-click `chief36s_tools.py`.
3. Choose **Open with** → **Python**.
   If Python is not in the list, choose **Choose another app** and pick Python.

### Windows (command line)
1. Open the folder, click the address bar, type `cmd`, press Enter.
2. Type this and press Enter:

```
py chief36s_tools.py
```

### macOS / Linux
Open a terminal in the folder and run:

```
python3 chief36s_tools.py
```

## Step 4: First run

The first time, a setup screen asks which system runs on your R36S:
**dArkOS** or **andr36oid**. Pick yours and click **Continue**.
You can switch later in the sidebar under **YOUR OS**.

## Using it with your card

1. Put your games SD card (card 2) in your computer, or connect the R36S
   with a USB cable.
2. In Chief36S Tools, click **Find Card** to check the card is found.
3. Pick a tool. Start with **All Games List** or **Covers: All**.

For ADB tools (andr36oid only): turn on **Connect to a computer** in the
andr36oid USB settings on the R36S, then plug the cable into the right
(OTG) port.

## Problems?

- **"python is not recognized" (Windows):** Python was installed without
  PATH. Re-run the Python installer, choose **Modify**, and tick
  **Add python.exe to PATH**. Or use `py chief36s_tools.py` instead.
- **Window does not open / "No module named tkinter":** install Tkinter
  (see Step 1 for your system).
- **Card not found:** use card 2 (the games card), try another USB port,
  and check the card shows up in Explorer/Finder first.
- **Something else:** run **Doctor Report** in the tool and copy the
  report into a GitHub issue.
