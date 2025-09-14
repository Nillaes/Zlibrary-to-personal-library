# Personal Library Generator
This project takes a dump of Zlibrary (you are on your own on how to get it) and creates a library in a format accepted by personal library systems (tested with LazyLibrarian and Jellyfin)

Since you are unlikely to want the whole dump and equally unlikely to have the 150Tb of space required for it, the script filters the dump (defaults to only English .epub) before creating the folder structure, extracting the cover from the .epub, and creating the .opf file.

The metadata is provided by OpenLibrary, for which I host my own copy from their public data dumps. You **need** to do this if you plan on going through a lot of books, instead of using their public API. You can find the dumps at [OpenLibrary Dumps](https://openlibrary.org/developers/dumps). To get this into a usable format (they come as txt files) you need to make it into a query-able database. I used [this](https://github.com/LibrariesHacked/openlibrary-search) repo as a guide. Be mindful you'll need ~250Gb of space and creating the database (the import section) will take ~48h to run.

## NOTE
I am currently working on doing fuzzy string matching for title and autor names since, as expected, there are a LOT wrong entries.

# Requirements
- MariaDb with Zlibrary metadata dumps
- PostgreSQL with OpenLibrary dump
- Python 3.10 (other versions might work)
- Stuff in requirements.txt

# Instructions
You need to provide the Zlibrary dumps in a folder called "data" they can be in subfolders, they need to be unzipped (normal folder with numbered files inside.) Do not include the metadata here as it might break everything. (untested)

You can change how the filtering works by editing core.py.

## Language
To change the accepted languages you have to edit the ACCEPTED_LANGUAGES constant at the top, follow my formatting or do your own just make sure it's a set for performance reason (O(1) lookup)

## Format
To change the accepted format(s) you will have to edit the SQL query in main.

#note: maybe make an easier way of changing this

## Edit DB Credentials
There are two sets of connection information for the two databases in main. Edit them to where you are hosting your databases.

## Running
Simply run core.py

In testing this ran ~3.7mill format matches per hour. This is how I measure it because I query from the database only files that match the format, I do not do the same for language. 

# Notes
The filtering is **VERY** conservative, it will only accept books that exactly match your filters and have pretty good metadata available in both databases. I decided to do it this way because Zlibrary has a lot of duplicates and wrong entries. It was important to me to only have good entries that pass and try to remove as much of the garbage as possible. Furthermore I am of the idea that the Zlibrary dumps will contain any book I might possibly want several times over. I trust that there is at least one really good match somewhere.

The plan is to have a filtered dump around 2Tb hence the very strict filtering.

I initially used EpubCheck to make sure every epub was a valid file. While I still think this is a good idea, I do not do this anymore because checking one file takes ~1.5s which is impractical when going through millions of files. If there is a better performing alternative I am not aware of it and I would love to know.