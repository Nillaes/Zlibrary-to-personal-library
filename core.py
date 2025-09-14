import os
from enum import Enum
import mariadb
import shutil
import psycopg2 # PostgreSQL
from concurrent.futures import ThreadPoolExecutor
from epubcheck import EpubCheck # awful performance and breaks multithreading 
import xml.etree.ElementTree as XMLTree # for .opf files
import zipfile # to xtract covers from epubs
import thefuzz
from conn import postgres_connection, mariadb_connection

# used for benchmarking
import time

# all possible ways to say english (according to chatGPT)
# NOT CaseSensitive
ACCEPTED_LANGUAGES = {
    "en", "eng", "english",
    # all IETF codes:
    "en-001", "en-150", "en-ae", "en-ag", "en-ai", "en-as", "en-at", "en-au",
    "en-bb", "en-be", "en-bm", "en-bs", "en-bw", "en-bz", "en-ca", "en-cc",
    "en-ch", "en-ck", "en-cm", "en-cx", "en-cy", "en-de", "en-dg", "en-dk",
    "en-dm", "en-er", "en-fi", "en-fj", "en-fk", "en-fm", "en-gb", "en-gd",
    "en-gg", "en-gh", "en-gi", "en-gm", "en-gu", "en-gy", "en-hk", "en-ie",
    "en-il", "en-im", "en-in", "en-io", "en-je", "en-jm", "en-ke", "en-ki",
    "en-kn", "en-ky", "en-lc", "en-lr", "en-ls", "en-mg", "en-mh", "en-mo",
    "en-mp", "en-ms", "en-mt", "en-mu", "en-mw", "en-my", "en-na", "en-nf",
    "en-ng", "en-nl", "en-nr", "en-nu", "en-nz", "en-pg", "en-ph", "en-pk",
    "en-pn", "en-pr", "en-pw", "en-rw", "en-sb", "en-sc", "en-sd", "en-se",
    "en-sg", "en-sh", "en-si", "en-sl", "en-ss", "en-sx", "en-sz", "en-tc",
    "en-tk", "en-to", "en-tt", "en-tv", "en-tz", "en-ug", "en-um", "en-us",
    "en-vc", "en-vg", "en-vi", "en-vu", "en-ws", "en-za", "en-zm", "en-zw",
}

#* zlibrary db fields
class Fields(Enum):
    folder = 0
    zlibrary_id = 1
    extension = 2
    md5 = 3
    md5_reported = 4
    language = 5
    ISBN = 6

#* OpenLibrary db fields 
class PostgreSQLFields(Enum):
    editionTitle = 0
    workTitle = 1
    author = 2
    editionSubtitle = 3
    workSubtitle = 4
    editionDescription = 5
    workDescription = 6
    editionKey = 7
    workKey = 8
    publisher = 9
    publishDate = 10

class BookInfo():
    def __init__(self, t, a, d, i, z, o, p, da, cov):
        self.title = t
        self.author = a
        self.description = d
        self.isbn = i
        self.zlibID = z
        self.OLID = o
        self.publisher = p
        self.date = da
        self.cover = cov
    
    
def getOpenLibraryEntry(ISBN : str) -> list:
    # This is the information that is needed to create the .opf file
    # TODO: remove unnecessary fields
    Postgres.execute(f"SELECT e.data->>'title' \"EditionTitle\", w.data->>'title' \"WorkTitle\", a.data->>'name' \"Name\", e.data->>'subtitle' \"EditionSubtitle\", w.data->>'subtitle' \"WorkSubtitle\", e.data->'description'->>'value' \"EditionDescription\", w.data->'description'->>'value' \"WorkDescription\", e.data->>'key' \"EditionKey\", w.data->>'key' \"WorkKey\", e.data->>'publishers' \"Publishers\",  e.data->>'publish_date' \"publishDate\" FROM editions e JOIN edition_isbns ei on ei.edition_key = e.key JOIN works w on w.key = e.work_key JOIN author_works a_w on a_w.work_key = w.key JOIN authors a on a_w.author_key = a.key WHERE ei.isbn = '{ISBN}'")
    return Postgres.fetchone()

def createOpfFile(info:BookInfo) -> bytes:
    root = XMLTree.Element("package", {"version":"2.0", "xmlns":"http://www.idpf.org/2007/opf"})
    metadata = XMLTree.SubElement(root, "metadata", {"xmlns:dc":"http://purl.org/dc/elements/1.1/", "xmlns:opf":"http://www.idpf.org/2007/opf"})
    
    title = XMLTree.SubElement(metadata, "dc:title")
    title.text = info.title
    
    language = XMLTree.SubElement(metadata, "dc:language")
    language.text = "en-us"
    
    author = XMLTree.SubElement(metadata, "dc:creator", {"opf:role":"aut"})
    author.text = info.author
    
    for i in info.isbn:
        isbn = XMLTree.SubElement(metadata, "dc:identifier", {"opf:scheme":"ISBN"})
        isbn.text = i
    
    opID = XMLTree.SubElement(metadata, "dc:identifier", {"opf:scheme":"OpenLibrary"})
    opID.text = info.OLID
    
    zLibID = XMLTree.SubElement(metadata, "dc:identifier", {"opf:scheme":"ZLibraryID"})
    zLibID.text = info.zlibID
    
    if info.publisher:
        for p in info.publisher:
            publisher = XMLTree.SubElement(metadata, "dc:publisher")
            publisher.text = p
    
    date = XMLTree.SubElement(metadata, "dc:date")
    date.text = info.date
    
    description = XMLTree.SubElement(metadata, "dc:description")
    description.text = info.description
    
    guide = XMLTree.SubElement(metadata, "guide")
    XMLTree.SubElement(guide, "reference", {"href":info.cover, "type":"cover", "title":"Cover"})
    
    return b"<?xml version=\"1.0\" encoding=\"UTF-8\"?>" + XMLTree.tostring(root)
    
def check_good_match(input : str, comparison : str|list) -> bool:
    if type(comparison) == str:
        conf = thefuzz.fuzz.token_sort_ration(input, comparison)
        if conf >= 90: return True
        else: return False
    if type(comparison) == list:
        conf = thefuzz.process.extractOne(input, comparison, scorer=thefuzz.fuzz.token_sort_ratio)
        if conf[1] >= 90: return True
        else: return False
    return False


    
# Processes an entry
# Returns -1 on rejection 
def process_entry(res : list) -> str|int:
    filePath = res[Fields.folder.value] + res[Fields.zlibrary_id.value]
    
    if res[Fields.language.value] not in ACCEPTED_LANGUAGES:
        #NOTE Might want to remove files not in english
        os.remove(os.fsencode(res[Fields.folder.value] + filename))
        return -1
    
    if os.path.exists(filePath):
        for b in res[Fields.ISBN.value].split(","):
            OLentry = getOpenLibraryEntry(b)
            if OLentry: break
        #If the isbn is not included in the OpenLibrary dump then we ignore it
        if not OLentry: return -1
        
        author = OLentry[PostgreSQLFields.author.value]
        #dealing with books that have "/" in the author
        author = author.replace("/", "AKA")
        # Missing author means that we cannot save the book
        if not author: return -1
        
        if OLentry[PostgreSQLFields.editionTitle.value]: title = OLentry[PostgreSQLFields.editionTitle.value]
        else: title = OLentry[PostgreSQLFields.workTitle.value]
        #dealing with books that have "/" in the title
        title = title.replace("/", "AKA").replace(":", "")
        # Missing title means that we cannot save the book
        # hence we discard it
        if not title: return -1
        
        if OLentry[PostgreSQLFields.editionDescription.value]: description = OLentry[PostgreSQLFields.editionDescription.value]
        else: description = OLentry[PostgreSQLFields.workDescription.value]
        
        if OLentry[PostgreSQLFields.editionKey.value]: olid = OLentry[PostgreSQLFields.editionKey.value].removeprefix("/books/")
        else: olid = OLentry[PostgreSQLFields.workKey.value].removeprefix("/works/")
        
        # They store the string representation of the array so here I make it back into an array
        publisher = OLentry[PostgreSQLFields.publisher.value]
        if publisher:
            publisher = publisher.removeprefix("[\"").removesuffix("\"]").split("\", \"")
        
        date = OLentry[PostgreSQLFields.publishDate.value]

        
        path = booksPath + author + "/" + title
        
        # Create folders and move the epub to the correct path
        os.makedirs(os.fsencode(path), exist_ok=True)
        shutil.copy(filePath, path + "/" + title + ".epub")
    
        # Extract the cover image    
        filename = ""
        with zipfile.ZipFile(filePath, "r") as z:
            exts = (".jpg", ".jpeg", ".png", ".gif", ".bmp", ".tiff", ".webp")

            for f in z.namelist():
                if f.lower().endswith(exts) and (1 + f.lower().find("cover")):
                    # Get just the filename (drop subfolders)
                    filename = os.path.basename(f)                
                    if not filename:  # skip folder entries
                        continue
                    with z.open(f) as src, open(path + "/" + filename, "wb") as dst:
                        dst.write(src.read())
        
        info = BookInfo(title, 
                        author, 
                        description, 
                        res[Fields.ISBN.value].split(","), 
                        res[Fields.zlibrary_id.value],
                        olid,
                        publisher,
                        date,            
                        filename)
        
        with open(path + "/" + title + ".opf", "wb") as f:
            f.write(createOpfFile(info))
        
        return res[Fields.zlibrary_id.value]
    return -1

if __name__ == "__main__":
    #* benchmarking
    print(time.time())
    db_config = mariadb_connection

    conn = mariadb.connect(**db_config)
    Zlib = conn.cursor()
    
    connection = psycopg2.connect(**postgres_connection)
    Postgres = connection.cursor()
    
    dataPath = os.fsencode("./data/")
    booksPath = "./Books/"
    
    indexRanges = []
    datasets = os.listdir(dataPath)
    for file in datasets:
        file = os.fsdecode(file)
        if file.startswith("proc-"):
            continue
        f = file.removeprefix("pilimi-zlib-").split("-")
        indexRanges.append((file, int(f[0]), int(f[1])))
    # IndexRanges looks like this
    # [('pilimi-zlib-0-119999', 0, 119999), ('pilimi-zlib-120000-419999', 120000, 419999), ('pilimi-zlib-7230000-9459999', 7230000, 9459999)]
    
    
    #! Testing sample data, comment for real run
    indexRanges = [('Test Sample', 7230000, 7238635)]
    
    for dataset in indexRanges:
        #Zlib.execute(f"SELECT '{os.fsdecode(dataPath) + dataset[0]}', CAST(books.zlibrary_id AS CHAR), LOWER(books.extension), books.md5, books.md5_reported, LOWER(REPLACE(books.language, '_', '-')), GROUP_CONCAT(isbn.isbn) FROM books JOIN isbn ON books.zlibrary_id=isbn.zlibrary_id WHERE books.zlibrary_id >= {dataset[1]} AND books.zlibrary_id <= {dataset[2]} AND LOWER(books.extension) = 'epub' GROUP BY books.zlibrary_id;")
        #! Testing sample data, comment vvv for real run. AND uncomment ^^^
        Zlib.execute(f"SELECT './test/Testset/', CAST(books.zlibrary_id AS CHAR), LOWER(books.extension), books.md5, books.md5_reported, LOWER(REPLACE(books.language, '_', '-')), GROUP_CONCAT(isbn.isbn) AS isbn FROM books JOIN isbn ON books.zlibrary_id=isbn.zlibrary_id WHERE books.zlibrary_id >= {dataset[1]} AND books.zlibrary_id <= {dataset[2]} AND LOWER(books.extension) = 'epub' GROUP BY books.zlibrary_id;")
        data = Zlib.fetchall()
        print(f"Fetched {len(data)} entries, filtering now...")
        
        with ThreadPoolExecutor(max_workers=5) as executor:
            executor.map(process_entry, data)

        print(f"Processed {dataset[0]!r}")
        #* benchmarking
        print(time.time())#
        #* At this point it should be safe to delete the directory with the data files
        #os.rmdir(os.fsdecode(dataPath) + dataset[0])
        
    Postgres.close()
    connection.close()
    Zlib.close()
    conn.close()