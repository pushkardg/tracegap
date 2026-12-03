# Anonymous review mirror

The repository names its author in about 16 files (`pyproject.toml`, `CITATION.cff`, `.zenodo.json`, `LICENSE`,
`README.md`, `DATASHEET.md`, the dataset card, launch notes and the paper sources), and in git history.
The anonymous mirror must hide all of them.

1. Push the repository to GitHub (public, or private with the mirror service authorized).
2. On https://anonymous.4open.science, create a mirror of it with these terms to anonymize (one per line):

   ```
   pushkardg
   pushkar87dg
   Pushkar
   Devanahalli
   Gopalakrishna
   Bothell
   pushkar87dg@gmail.com
   ```

   The service shows file contents, not git history, so commit authors are not exposed; it also replaces the
   terms in file paths and URLs (e.g. `github.com/pushkardg/tracegap`, the Hugging Face dataset URL).
3. Set the mirror URL to `https://anonymous.4open.science/r/tracegap` (the letter's `\codeurl` in anonymous mode)
   or update `\codeurl` in `paper/ailet/tracegap_ailet.tex` to the URL the service assigns.
4. Open the mirror in a private browser window and search it for each term above, and for "Independent
   Researcher", before submitting.

Check: `git grep -il -e pushkar -e devanahalli -e gopalakrishna -e bothell` lists every file that needs the mirror.
