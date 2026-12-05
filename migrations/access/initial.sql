CREATE TYPE user_role AS ENUM ('guest','staff','admin');

CREATE TABLE users (
	id UUID NOT NULL,
	login VARCHAR(80) NOT NULL,
	display_name VARCHAR(120) NOT NULL,
	password_hash TEXT NOT NULL,
	role user_role NOT NULL,
	is_active BOOLEAN NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (login)
)

;

CREATE TABLE sessions (
	id UUID NOT NULL,
	user_id UUID NOT NULL,
	token_hash CHAR(64) NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT session_period CHECK (expires_at > created_at),
	FOREIGN KEY(user_id) REFERENCES users (id),
	UNIQUE (token_hash)
)

;
CREATE INDEX ix_sessions_user_id ON sessions (user_id);

CREATE TABLE staff_hotels (
	user_id UUID NOT NULL,
	hotel_id UUID NOT NULL,
	PRIMARY KEY (user_id, hotel_id),
	FOREIGN KEY(user_id) REFERENCES users (id)
)

;
