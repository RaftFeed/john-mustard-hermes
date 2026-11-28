# Google Sheets mirror

One-way monitoring copy of logbook and finance entries.

- Surface: the `sync` action of `john_logbook` (`native/plugins/john/sheets.py`)
- SQLite stays authoritative; failed sync keeps dirty state for retry
- Activity columns: tanggal, jam, keterangan, file, tipe, chatlog
- Finance columns: Tanggal, Jam, Tipe, Kategori, Nominal, Keterangan, File, chatlog
- Official plugin: deployed by the owner, never modified by self-update
