"""
database.py — manages all interactions with the SQLite database.
"""

import sqlite3
import csv
import os
import math
import json
from flask_app.utils.embeddings import generate_embedding

# Path to the SQLite database file
DB_PATH = 'flask_app/database/resume.db'

# Tables must be created in this order because of foreign key relationships.
TABLE_ORDER = ['institutions', 'positions', 'experiences', 'skills', 'llm_roles']


class database:
    """
    Manages all interactions with the SQLite resume database.
    """

    def __init__(self):
        self.db_path = DB_PATH
        if not os.path.exists(self.db_path):
            self.createTables(purge=True)
        else:
            self.backfillEmbeddings()

    # ------------------------------------------------------------------
    # CORE QUERY FUNCTION
    # ------------------------------------------------------------------

    def query(self, sql, params=()):
        with sqlite3.connect(self.db_path) as connection:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.row_factory = sqlite3.Row
            cursor = connection.cursor()
            cursor.execute(sql, params)
            results = []
            if sql.strip().upper().startswith(('SELECT', 'PRAGMA')):
                results = [dict(row) for row in cursor.fetchall()]
            connection.commit()
            return results

    # ------------------------------------------------------------------
    # HOMEWORK 1 ADDITIONS: LLM ROLES & DYNAMIC INSERTS
    # ------------------------------------------------------------------

    def getLLMRoles(self):
        """Fetch all LLM roles/experts from the llm_roles table as a dictionary."""
        rows = self.query("SELECT * FROM llm_roles")
        return {row['role']: row for row in rows}

    def insertRows(self, table, columns, values):
        """
        Insert one row into `table`. Values starting with '(SELECT' are inlined directly.
        """
        if table not in TABLE_ORDER:
            raise ValueError(f"Invalid table name: {table}")

        value_sql, bound_params = [], []
        for value in values:
            if isinstance(value, str) and value.strip().startswith("(SELECT"):
                value_sql.append(value)
            else:
                value_sql.append("?")
                bound_params.append(value)
        sql = f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({', '.join(value_sql)})"
        self.query(sql, tuple(bound_params))
        self.backfillEmbeddings()

    # ------------------------------------------------------------------
    # TABLE SETUP
    # ------------------------------------------------------------------

    def createTables(self, purge=False):
        data_folder = 'flask_app/database/'

        if purge:
            for table in reversed(TABLE_ORDER):
                self.query(f"DROP TABLE IF EXISTS {table}")

        for table in TABLE_ORDER:
            self._create_table(data_folder, table)
            self._seed_table(data_folder, table)

        self.backfillEmbeddings()

    def _create_table(self, data_folder, table):
        sql_file = os.path.join(data_folder, 'create_tables', f'{table}.sql')
        if os.path.exists(sql_file):
            with open(sql_file, encoding='utf-8') as f:
                self.query(f.read())

    def _seed_table(self, data_folder, table):
        csv_file = os.path.join(data_folder, 'initial_data', f'{table}.csv')

        if not os.path.exists(csv_file):
            return

        with open(csv_file, encoding='utf-8') as f:
            reader = csv.DictReader(f)
            rows = list(reader)

        if not rows:
            return

        with sqlite3.connect(self.db_path) as connection:
            cursor = connection.cursor()

            for row in rows:
                if 'embedding' in [c.lower() for c in row.keys()] and not row.get('embedding'):
                    text_to_embed = " ".join([str(v) for k, v in row.items() if k.lower() != 'embedding' and v])
                    embedding_vector = generate_embedding(text_to_embed)
                    row['embedding'] = json.dumps(embedding_vector) if embedding_vector else None

                row_values = [None if cell == 'NULL' or cell == '' else cell for cell in row.values()]
                placeholders = ', '.join(['?' for _ in row_values])
                col_names = ', '.join(row.keys())
                sql = f"INSERT OR IGNORE INTO {table} ({col_names}) VALUES ({placeholders})"
                cursor.execute(sql, tuple(row_values))

            connection.commit()
        print(f" Loaded data for table: {table}")

    # ------------------------------------------------------------------
    # RESUME DATA
    # ------------------------------------------------------------------

    def getResumeData(self):
        resume = {}

        for institution in self.query("SELECT * FROM institutions"):
            inst_id = institution['inst_id']
            resume[inst_id] = dict(institution)
            resume[inst_id]['positions'] = {}

            positions = self.query(
                "SELECT * FROM positions WHERE inst_id = ? ORDER BY start_date DESC",
                (inst_id,)
            )

            for position in positions:
                pos_id = position['position_id']
                resume[inst_id]['positions'][pos_id] = dict(position)
                resume[inst_id]['positions'][pos_id]['experiences'] = {}

                experiences = self.query(
                    "SELECT * FROM experiences WHERE position_id = ? ORDER BY start_date DESC",
                    (pos_id,)
                )

                for experience in experiences:
                    exp_id = experience['experience_id']
                    resume[inst_id]['positions'][pos_id]['experiences'][exp_id] = dict(experience)
                    resume[inst_id]['positions'][pos_id]['experiences'][exp_id]['skills'] = {}

                    skills = self.query(
                        "SELECT * FROM skills WHERE experience_id = ?",
                        (exp_id,)
                    )

                    for skill in skills:
                        skill_id = skill['skill_id']
                        resume[inst_id]['positions'][pos_id]['experiences'][exp_id]['skills'][skill_id] = dict(skill)

        self._format_dates(resume)
        return resume

    def _format_dates(self, resume):
        for institution in resume.values():
            for position in institution['positions'].values():
                position['start_date'] = self._short_date(position.get('start_date'))
                position['end_date'] = self._short_date(position.get('end_date')) or 'Present'

                for experience in position['experiences'].values():
                    experience['start_date'] = self._short_date(experience.get('start_date'))
                    experience['end_date'] = self._short_date(experience.get('end_date')) or ''

    def _short_date(self, date_string):
        if date_string:
            return str(date_string)[:7]
        return None

    def getResumeText(self):
        resume = self.getResumeData()
        lines = []

        for institution in resume.values():
            lines.append(f"\nInstitution: {institution['name']} ({institution['type']}) — {institution.get('city', '')}, {institution.get('state', '')}")

            for position in institution['positions'].values():
                lines.append(f"  Position: {position['title']} ({position['start_date']} to {position['end_date']})")
                lines.append(f"  Responsibilities: {position.get('responsibilities', '')}")

                for experience in position['experiences'].values():
                    lines.append(f"    Experience: {experience['name']} — {experience.get('description', '')}")

                    for skill in experience['skills'].values():
                        lines.append(f"      Skill: {skill['name']} (level {skill['skill_level']}/10)")

        return '\n'.join(lines)

    # ------------------------------------------------------------------
    # HOMEWORK 2 ADDITIONS: VECTOR SEARCH & COSINE SIMILARITY
    # ------------------------------------------------------------------

    def cosine_similarity(self, v1, v2):
        if not v1 or not v2 or len(v1) != len(v2):
            return 0.0
        dot_product = sum(a * b for a, b in zip(v1, v2))
        magnitude1 = math.sqrt(sum(a * a for a in v1))
        magnitude2 = math.sqrt(sum(b * b for b in v2))

        if magnitude1 == 0 or magnitude2 == 0:
            return 0.0

        return dot_product / (magnitude1 * magnitude2)

    def vector_search(self, table_name, query_text, top_k=3):
        if table_name not in TABLE_ORDER:
            raise ValueError(f"Invalid table name for vector search: {table_name}")

        query_vector = generate_embedding(query_text)
        if not query_vector:
            return []

        rows = self.query(f"SELECT * FROM {table_name} WHERE embedding IS NOT NULL")
        
        scored_rows = []
        for row in rows:
            try:
                row_vector = json.loads(row['embedding'])
                score = self.cosine_similarity(query_vector, row_vector)
                row_dict = dict(row)
                row_dict['similarity_score'] = score
                scored_rows.append(row_dict)
            except Exception:
                continue

        scored_rows.sort(key=lambda x: x['similarity_score'], reverse=True)
        return scored_rows[:top_k]

    def backfillEmbeddings(self):
        """
        توليد وحفظ الـ Embeddings للصفوف التي تحتوي على قيم NULL.
        """
        for table in TABLE_ORDER:
            if table == 'llm_roles':
                continue

            columns_info = self.query(f"PRAGMA table_info({table})")
            col_names = [col['name'].lower() for col in columns_info]
            if 'embedding' not in col_names:
                continue

            rows = self.query(f"SELECT * FROM {table} WHERE embedding IS NULL")
            if not rows:
                continue

            pk_col = columns_info[0]['name']

            for row in rows:
                text_parts = [
                    str(v) for k, v in row.items()
                    if k.lower() != 'embedding' and k != pk_col and v
                ]
                text_to_embed = " ".join(text_parts)

                if text_to_embed:
                    vector = generate_embedding(text_to_embed)
                    if vector and vector[0] != 0.0:
                        self.query(
                            f"UPDATE {table} SET embedding = ? WHERE {pk_col} = ?",
                            (json.dumps(vector), row[pk_col])
                        )
            print(f"  Backfilled embeddings for table: {table}")