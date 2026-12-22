-- Обращения из плеера. Фото и журнал хранит Telegram, здесь только их file_id.
CREATE TABLE tickets (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  key_hash TEXT NOT NULL,                   -- SHA-256 ключа, который знает только телефон автора: по нему он видит ответ
  kind TEXT NOT NULL CHECK (kind IN ('idea', 'broken', 'not_working')),
  text TEXT NOT NULL,
  contact TEXT NOT NULL DEFAULT '',
  info TEXT NOT NULL DEFAULT '',            -- версия плеера, телефон, последняя ошибка
  status TEXT NOT NULL DEFAULT 'new' CHECK (status IN ('new', 'progress', 'review', 'done')),
  answers TEXT NOT NULL DEFAULT '[]',       -- [{text, at}]
  files TEXT NOT NULL DEFAULT '[]',         -- [{type: photo|log, id}]
  note TEXT NOT NULL DEFAULT '',            -- заметка владельца, автору не видна
  card_message_id INTEGER,
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL
);
CREATE INDEX tickets_status ON tickets (status, updated_at);
CREATE INDEX tickets_created ON tickets (created_at);
