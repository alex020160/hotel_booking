CREATE EXTENSION IF NOT EXISTS btree_gist;
CREATE TYPE booking_status AS ENUM ('confirmed','cancelled');

CREATE TABLE hotels (
	id UUID NOT NULL,
	name VARCHAR(120) NOT NULL,
	timezone VARCHAR(64) NOT NULL,
	PRIMARY KEY (id)
)

;

CREATE TABLE categories (
	id UUID NOT NULL,
	hotel_id UUID NOT NULL,
	name VARCHAR(80) NOT NULL,
	capacity SMALLINT NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (hotel_id, name),
	UNIQUE (id, hotel_id),
	CONSTRAINT capacity_positive CHECK (capacity > 0),
	FOREIGN KEY(hotel_id) REFERENCES hotels (id)
)

;

CREATE TABLE rooms (
	id UUID NOT NULL,
	hotel_id UUID NOT NULL,
	category_id UUID NOT NULL,
	code VARCHAR(20) NOT NULL,
	description TEXT NOT NULL,
	is_active BOOLEAN NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(category_id, hotel_id) REFERENCES categories (id, hotel_id),
	UNIQUE (hotel_id, code),
	FOREIGN KEY(hotel_id) REFERENCES hotels (id)
)

;
CREATE INDEX ix_rooms_hotel_category ON rooms (hotel_id, category_id);

CREATE TABLE bookings (
	id UUID NOT NULL,
	room_id UUID NOT NULL,
	guest_id UUID NOT NULL,
	created_by UUID NOT NULL,
	check_in DATE NOT NULL,
	check_out DATE NOT NULL,
	guest_count SMALLINT NOT NULL,
	status booking_status DEFAULT 'confirmed' NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	cancelled_at TIMESTAMP WITH TIME ZONE,
	request_key UUID NOT NULL,
	request_hash CHAR(64) NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_booking_command UNIQUE (created_by, request_key),
	CONSTRAINT booking_period CHECK (check_out > check_in),
	CONSTRAINT guests_positive CHECK (guest_count > 0),
	CONSTRAINT cancelled_state CHECK ((status='confirmed' AND cancelled_at IS NULL) OR (status='cancelled' AND cancelled_at IS NOT NULL)),
	FOREIGN KEY(room_id) REFERENCES rooms (id)
)

;
CREATE INDEX ix_booking_guest_created ON bookings (guest_id, created_at, id);
ALTER TABLE bookings ADD CONSTRAINT bookings_no_overlap EXCLUDE USING gist (room_id WITH =, daterange(check_in,check_out,'[)') WITH &&) WHERE (status='confirmed');
