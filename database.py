import sqlite3
from contextlib import closing

DB_NAME = "clashforces.db"
START_RATING = 1500
ELO_K = 32


def _connect():
    conn = sqlite3.connect(DB_NAME)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    """Initializes the database and creates the necessary tables."""
    with closing(_connect()) as conn, conn:
        # Discord ID -> Codeforces handle
        conn.execute('''
            CREATE TABLE IF NOT EXISTS users (
                discord_id INTEGER PRIMARY KEY,
                cf_handle TEXT NOT NULL
            )
        ''')
        # Team membership: each Discord user is in at most one team
        conn.execute('''
            CREATE TABLE IF NOT EXISTS teams (
                discord_id INTEGER PRIMARY KEY,
                team_name TEXT NOT NULL,
                FOREIGN KEY (discord_id) REFERENCES users (discord_id)
            )
        ''')
        # One row per existing team: its Elo rating and record
        conn.execute('''
            CREATE TABLE IF NOT EXISTS team_ratings (
                team_name TEXT PRIMARY KEY COLLATE NOCASE,
                rating INTEGER NOT NULL DEFAULT 1500,
                wins INTEGER NOT NULL DEFAULT 0,
                losses INTEGER NOT NULL DEFAULT 0,
                draws INTEGER NOT NULL DEFAULT 0
            )
        ''')


# ---------------------------------------------
# Users
# ---------------------------------------------
def link_user(discord_id, cf_handle):
    """Links or updates a Discord user's Codeforces handle."""
    with closing(_connect()) as conn, conn:
        conn.execute('''
            INSERT INTO users (discord_id, cf_handle)
            VALUES (?, ?)
            ON CONFLICT(discord_id) DO UPDATE SET cf_handle = excluded.cf_handle
        ''', (discord_id, cf_handle.lower()))


def get_cf_handle(discord_id):
    """Retrieves the Codeforces handle for a given Discord ID."""
    with closing(_connect()) as conn:
        row = conn.execute('SELECT cf_handle FROM users WHERE discord_id = ?', (discord_id,)).fetchone()
    return row[0] if row else None


def get_discord_id(cf_handle):
    """Returns the Discord ID already linked to a Codeforces handle, if any."""
    with closing(_connect()) as conn:
        row = conn.execute('SELECT discord_id FROM users WHERE cf_handle = ?', (cf_handle.lower(),)).fetchone()
    return row[0] if row else None


# ---------------------------------------------
# Teams
# ---------------------------------------------
def get_team_name(name):
    """Returns the team's name as it was created (case-insensitive lookup), or None."""
    with closing(_connect()) as conn:
        row = conn.execute('SELECT team_name FROM team_ratings WHERE team_name = ?', (name,)).fetchone()
    return row[0] if row else None


def get_user_team(discord_id):
    with closing(_connect()) as conn:
        row = conn.execute('SELECT team_name FROM teams WHERE discord_id = ?', (discord_id,)).fetchone()
    return row[0] if row else None


def create_team(name, discord_id):
    with closing(_connect()) as conn, conn:
        conn.execute('INSERT INTO team_ratings (team_name, rating) VALUES (?, ?)', (name, START_RATING))
        conn.execute('INSERT INTO teams (discord_id, team_name) VALUES (?, ?)', (discord_id, name))


def join_team(name, discord_id):
    with closing(_connect()) as conn, conn:
        conn.execute('INSERT INTO teams (discord_id, team_name) VALUES (?, ?)', (discord_id, name))


def leave_team(discord_id):
    """Removes the user from their team. Returns (team_name, disbanded)."""
    with closing(_connect()) as conn, conn:
        row = conn.execute('SELECT team_name FROM teams WHERE discord_id = ?', (discord_id,)).fetchone()
        if not row:
            return None, False
        name = row[0]
        conn.execute('DELETE FROM teams WHERE discord_id = ?', (discord_id,))
        left = conn.execute('SELECT COUNT(*) FROM teams WHERE team_name = ?', (name,)).fetchone()[0]
        if left == 0:
            conn.execute('DELETE FROM team_ratings WHERE team_name = ?', (name,))
        return name, left == 0


def get_team_members(name):
    """List of (discord_id, cf_handle) for every member of the team."""
    with closing(_connect()) as conn:
        return conn.execute('''
            SELECT t.discord_id, u.cf_handle FROM teams t
            JOIN users u ON u.discord_id = t.discord_id
            WHERE t.team_name = ? ORDER BY u.cf_handle
        ''', (name,)).fetchall()


def get_team_stats(name):
    with closing(_connect()) as conn:
        row = conn.execute(
            'SELECT team_name, rating, wins, losses, draws FROM team_ratings WHERE team_name = ?', (name,)
        ).fetchone()
    return dict(zip(("name", "rating", "wins", "losses", "draws"), row)) if row else None


def list_teams():
    """All teams, best rating first: (name, rating, wins, losses, draws, size)."""
    with closing(_connect()) as conn:
        return conn.execute('''
            SELECT r.team_name, r.rating, r.wins, r.losses, r.draws,
                   (SELECT COUNT(*) FROM teams t WHERE t.team_name = r.team_name)
            FROM team_ratings r ORDER BY r.rating DESC, r.team_name
        ''').fetchall()


def record_team_result(team_a, team_b, score_a):
    """Applies an Elo update. score_a is 1 (A won), 0 (B won) or 0.5 (draw).

    Returns {team_name: (old_rating, new_rating)}; teams that were disbanded meanwhile are skipped.
    """
    with closing(_connect()) as conn, conn:
        ratings = {}
        for name in (team_a, team_b):
            row = conn.execute('SELECT rating FROM team_ratings WHERE team_name = ?', (name,)).fetchone()
            if row:
                ratings[name] = row[0]
        if len(ratings) < 2:
            return {}
        ra, rb = ratings[team_a], ratings[team_b]
        expected_a = 1 / (1 + 10 ** ((rb - ra) / 400))
        delta = round(ELO_K * (score_a - expected_a))
        result = {team_a: (ra, ra + delta), team_b: (rb, rb - delta)}
        for name, score in ((team_a, score_a), (team_b, 1 - score_a)):
            column = "wins" if score == 1 else "losses" if score == 0 else "draws"
            conn.execute(
                f'UPDATE team_ratings SET rating = ?, {column} = {column} + 1 WHERE team_name = ?',
                (result[name][1], name),
            )
        return result
