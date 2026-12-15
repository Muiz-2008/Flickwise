# Deploying Flickwise

**PythonAnywhere** is recommended for hosting because its free tier runs Flask and keeps files between restarts, so the SQLite database is not lost. (Some other free hosts wipe the disk on every restart, which would erase all users and ratings.)

> Menu labels on PythonAnywhere may differ slightly from those below; the steps stay the same.

## 0. Put the code on GitHub first
Run `flask --app app fetch-artwork` on your laptop first (see the README), so that `data/artwork.csv` exists. Then, from the project folder:
```bash
git init
git add .
git commit -m "Flickwise movie recommendation system"
git branch -M main
git remote add origin https://github.com/<your-username>/<repo-name>.git
git push -u origin main
```
If the repository should be public, change it under GitHub → Settings → General → Danger Zone → Change visibility. `.gitignore` already keeps out the virtual environment and the local database.

## 1. Create the account
Sign up for a free "Beginner" account at pythonanywhere.com. Your site will be at `https://<pa-username>.pythonanywhere.com`.

## 2. Get the code and install packages
Open **Consoles → Bash** and run:
```bash
git clone https://github.com/<your-username>/<repo-name>.git
cd <repo-name>
mkvirtualenv --python=python3.10 flickwise   # use 3.10 or any newer version offered
pip install -r requirements.txt
```
Installing scikit-learn can take a few minutes.

## 3. Create the database, load movies, create the admin
Still in the same console (the virtualenv is active, and the prompt shows `(flickwise)`):
```bash
flask --app app init-db
flask --app app seed          # also attaches posters from data/artwork.csv
flask --app app create-admin
```
The server does **not** need a TMDB key: the poster references come from `data/artwork.csv`, and visitors' browsers load the images directly from TMDB. (PythonAnywhere free accounts can only call approved websites, so this avoids depending on that list.) A key on the server is needed only if admins want new movies to get posters automatically. In that case, also add `os.environ["TMDB_API_KEY"] = "..."` to the WSGI file below, and check that TMDB is allowed for your account.

Keep the admin username and password somewhere safe, never in GitHub.

## 4. Create the web app
1. Open the **Web** tab → **Add a new web app** → **Manual configuration** (not the "Flask" quick-start) → choose the **same Python version** as the virtualenv.
2. In **Virtualenv**, enter `/home/<pa-username>/.virtualenvs/flickwise`.
3. In **Code → Source code**, enter `/home/<pa-username>/<repo-name>`.
4. Click the **WSGI configuration file** link, delete everything in it, and paste:
   ```python
   import os
   import sys

   project = "/home/<pa-username>/<repo-name>"
   if project not in sys.path:
       sys.path.insert(0, project)

   # Generate your own value with:  python3 -c "import secrets; print(secrets.token_hex(32))"
   os.environ["SECRET_KEY"] = "<paste-a-long-random-value-here>"
   os.environ["SESSION_COOKIE_SECURE"] = "1"

   from app import create_app
   application = create_app()
   ```
   Keep this secret key only here. Never commit it to GitHub.
5. Under **Static files**, add URL `/static/` with directory `/home/<pa-username>/<repo-name>/app/static`.
6. Under **Security**, turn on **Force HTTPS**.
7. Click the green **Reload** button and open your site.

## 5. Check it works
- [ ] The home page loads and shows 96 movies with posters, and the featured banner has a backdrop
- [ ] A movie page plays its trailer
- [ ] You can sign up, log in, rate a movie and see "For you" recommendations
- [ ] The admin account can add, edit and delete a movie
- [ ] A missing page (e.g. `/movies/99999`) shows the friendly "Not found" page

If something fails, open **Web → Log files → Error log**. The last lines show the Python traceback.

## Updating the live site later
```bash
cd ~/<repo-name>
git pull
workon flickwise
pip install -r requirements.txt   # only if requirements changed
```
Then click **Reload** on the Web tab. The database file in `instance/` is not touched by `git pull`.

## Keep the site online
Free web apps must be renewed periodically: the Web tab shows an expiry date with a button to extend it, so check it regularly.
