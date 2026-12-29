# Notes

How to put a note on the site:

1. Run `python -m ppf brief --week 2026-12-28`, with any day of the week you want. It writes a fact sheet to `notes/facts`.
2. Write the note in a new file in this folder, named by its date, such as `2027-01-04.md`. Start it with a line like `# Title`.
3. Run `python -m ppf site` and open `_site/notes.html`. If a number in the note isn't in a fact sheet or in `RESULTS.md`, the note is left off the page and the output says which number.
4. Commit the note and its fact sheet.

The Notes page and its place in the menu appear with the first note.
