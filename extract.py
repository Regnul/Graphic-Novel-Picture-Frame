import fitz  # PyMuPDF
import os
from pathlib import Path

BASE_DIR = Path(__file__).parent.resolve()
BOOKS_DIR = BASE_DIR / "my_books"
CACHE_DIR = BASE_DIR / "extracted_pages"
CACHE_DIR.mkdir(exist_ok=True)

def extract_pages():
    supported_extensions = ['.pdf', '.epub']
    page_counter = 0

    if not any(BOOKS_DIR.iterdir()) if BOOKS_DIR.exists() else True:
        BOOKS_DIR.mkdir(exist_ok=True)
        print("Put your PDF or EPUB files into the 'my_books' folder and run this script again.")
        return

    for file_path in BOOKS_DIR.iterdir():
        if file_path.suffix.lower() in supported_extensions:
            book_prefix = file_path.stem.replace(" ", "_")
            print(f"Extracting: {file_path.name}...")
            try:
                doc = fitz.open(file_path)
                for page_num in range(len(doc)):
                    page = doc.load_page(page_num)
                    # 2x zoom matrix ensures text in the graphic novel stays sharp
                    pix = page.get_pixmap(matrix=fitz.Matrix(2, 2)) 
                    
                    output_filename = CACHE_DIR / f"{book_prefix}_page_{page_counter:05d}.png"
                    pix.save(str(output_filename))
                    page_counter += 1
            except Exception as e:
                print(f"Error processing {file_path.name}: {e}")

    print(f"\nSuccess! Total frames cached: {page_counter}")

if __name__ == "__main__":
    extract_pages()