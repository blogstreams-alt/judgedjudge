DROP TABLE IF EXISTS judge_ruling_files;
CREATE TABLE judge_ruling_files (person_id INTEGER PRIMARY KEY, name TEXT, rulings INTEGER, panel INTEGER, author INTEGER, joined INTEGER, first_date TEXT, last_date TEXT, courts TEXT, zones TEXT, file TEXT, bytes INTEGER);
