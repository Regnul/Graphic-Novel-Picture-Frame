Graphic Novel Frame Controls

A Python-based desktop application for the automated reading of comic books, webtoons, and graphic novels on a dedicated monitor as a passive viewer or a dedicated reader. It is best run with a vertical setup of that monitor- which can be chosen in windows display settings on rotatable monitors. 

This project is a PDF/EPUB viewer with a dark-mode user interface and a ring-buffered background processing queue.

Core Features

Format Support: Extracts and displays .pdf and .epub files.

Dual Display Modes:

Page-by-Page: Displays single pages sequentially.

Continuous Scroll: Stitches pages together for vertical scrolling.

Rendering Engine: Uses Pygame and SDL2 for the display viewport.

Memory Management: Uses a threaded, look-ahead/look-behind ring buffer cache. It keeps a specific number of pages in RAM rather than loading the entire file at once.

Dual-Pane Session Manager: An interface built with CustomTkinter to manage the "Library" of extracted books and build custom "Session" queues.

Persistent State: Saves the library and session sorting state to a JSON file and restores it on the next launch.

Multi-Monitor Support: Detects the monitor where the control panel is located and launches the viewing engine on that screen.

Keyboard Controls: Navigation controls to jump pages, switch books, or manually scroll during playback.

Evolution and Design Choices

The application's architecture includes the following design choices and limitations:

UI Overhaul (Tkinter to CustomTkinter): The interface uses CustomTkinter for the modern and dark-mode aesthetic. Standard tk.Listbox widgets are retained because CustomTkinter does not natively support shift-click/ctrl-click multi-selection for list items.

Layout Engine: The UI uses strict grid() layouts instead of pack() to prevent long string lengths (like filenames) from expanding columns and overlapping adjacent UI elements.

Rendering and CPU Overhead: The display engine uses Pygame. Image decoding, scaling (Lanczos resampling), and memory management are handled by the Pillow (PIL) library in a background worker thread. Python Global Interpreter Lock prevents poor thread behavior but runs significantly within the core it has claimed. This process is highly CPU-bound and will consume processing power while running, which may impact other demanding applications running concurrently. This is far superior to system RAM. 

Extraction Logic: File extraction runs in a background thread to prevent the main UI thread from freezing during I/O operations.

Disabled Book Jumping for Scroll Mode: The Shift + Left/Right shortcut (jump to the next/previous book) is disabled for "Continuous Scroll" mode. Computing boundaries for next-book jumps was not considered. EPUBS and manga chapters are logical continuation points. Continuous scroll books are built using another program that likely creates a single PDF for webcomics as the original intent. Skip is not meant to encourage that kind of jump and this is best handled as a choice when selecting session titles. 

Installation

Clone the repository.

Install the required dependencies:

pip install PyMuPDF Pillow pygame customtkinter


Run the application:

python interface.pyw


Usage

Create a new folder in your project root directory called My Books as this is ignored by github

Place .pdf or .epub files into the my_books directory, or use the "Browse" button.

Click "Configure & Extract". Select the format (Page-by-Page or Continuous Scroll) for each file.

Extracted files will populate in "My Library".

Move files to "My Session" and sort them as needed.

Define the auto-scroll speed or page-turn interval.

Move the application window to the target reading monitor.

Click "Launch Frame".
