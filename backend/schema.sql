CREATE TABLE IF NOT EXISTS User (
  userId INTEGER PRIMARY KEY AUTOINCREMENT,
  firstName VARCHAR(50) NOT NULL,
  lastName VARCHAR(50) NOT NULL,
  email VARCHAR(50) NOT NULL UNIQUE,
  phoneNumber VARCHAR(50),
  passwordHash VARCHAR(255) NOT NULL,
  lastLatitude DECIMAL(10,7),
  lastLongitude DECIMAL(10,7),
  lastUpdated DATETIME,
  lastSpeed DECIMAL(6,3),
  batteryLevel INT,
  pauseSharing INT NOT NULL DEFAULT 0,
  arrivalNotifications INT NOT NULL DEFAULT 1,
  lowBatteryNotifications INT NOT NULL DEFAULT 1,
  completedDriveNotifications INT NOT NULL DEFAULT 1,
  severeWeatherNotifications INT NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS Circle (
  circleId INTEGER PRIMARY KEY AUTOINCREMENT,
  name VARCHAR(50) NOT NULL,
  ownerId INTEGER NOT NULL REFERENCES User(userId),
  inviteCode VARCHAR(10)
);

CREATE TABLE IF NOT EXISTS CircleMembers (
  circleId INTEGER NOT NULL REFERENCES Circle(circleId),
  userId INTEGER NOT NULL REFERENCES User(userId),
  muted INT NOT NULL DEFAULT 0,
  PRIMARY KEY (circleId, userId)
);

-- Someone waiting to get into a circle. If invitedBy is empty they asked with the
-- circle's code and the owner decides. Otherwise a member invited them and they decide.
CREATE TABLE IF NOT EXISTS CircleRequests (
  circleId INTEGER NOT NULL REFERENCES Circle(circleId),
  userId INTEGER NOT NULL REFERENCES User(userId),
  invitedBy INTEGER REFERENCES User(userId),
  time DATETIME NOT NULL,
  PRIMARY KEY (circleId, userId)
);

CREATE TABLE IF NOT EXISTS Places (
  placeId INTEGER PRIMARY KEY AUTOINCREMENT,
  userId INTEGER NOT NULL REFERENCES User(userId),
  circleId INTEGER NOT NULL REFERENCES Circle(circleId),
  name VARCHAR(50) NOT NULL,
  address VARCHAR(255),
  latitude DECIMAL(10,7) NOT NULL,
  longitude DECIMAL(10,7) NOT NULL,
  radius DECIMAL(10,5) NOT NULL
);

-- Whether a person is inside a place right now, so a jumpy GPS at the edge
-- doesn't send "arrived" and "left" over and over.
CREATE TABLE IF NOT EXISTS PlaceVisits (
  placeId INTEGER NOT NULL,
  userId INTEGER NOT NULL,
  inside INT NOT NULL,
  PRIMARY KEY (placeId, userId)
);

CREATE TABLE IF NOT EXISTS Alerts (
  alertId INTEGER PRIMARY KEY AUTOINCREMENT,
  circleId INTEGER NOT NULL REFERENCES Circle(circleId),
  userId INTEGER NOT NULL REFERENCES User(userId),
  name VARCHAR(50) NOT NULL,
  latitude DECIMAL(10,7),
  longitude DECIMAL(10,7),
  address VARCHAR(255),
  time DATETIME NOT NULL,
  resolved INT NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS Routes (
  routeId INTEGER PRIMARY KEY AUTOINCREMENT,
  userId INTEGER NOT NULL REFERENCES User(userId),
  startingLat DECIMAL(10,7) NOT NULL,
  startingLong DECIMAL(10,7) NOT NULL,
  endLat DECIMAL(10,7) NOT NULL,
  endLong DECIMAL(10,7) NOT NULL,
  secondsTaken INT,
  distanceMiles DECIMAL(8,3),
  topSpeed DECIMAL(6,3),
  startTime DATETIME NOT NULL,
  endTime DATETIME NOT NULL,
  lastMoving DATETIME NOT NULL,
  finished INT NOT NULL DEFAULT 0,
  startAddress VARCHAR(255),
  endAddress VARCHAR(255)
);

CREATE TABLE IF NOT EXISTS Notifications (
  notificationId INTEGER PRIMARY KEY AUTOINCREMENT,
  userId INTEGER NOT NULL REFERENCES User(userId),
  type VARCHAR(20) NOT NULL,
  message VARCHAR(255) NOT NULL,
  time DATETIME NOT NULL,
  uniqueKey VARCHAR(255),
  isRead INT NOT NULL DEFAULT 0,
  UNIQUE (userId, uniqueKey)
);

CREATE TABLE IF NOT EXISTS RoutePoints (
  pointId INTEGER PRIMARY KEY AUTOINCREMENT,
  routeId INTEGER NOT NULL REFERENCES Routes(routeId) ON DELETE CASCADE,
  latitude DECIMAL(10,7) NOT NULL,
  longitude DECIMAL(10,7) NOT NULL,
  time DATETIME NOT NULL,
  speed DECIMAL(6,3)
);

CREATE INDEX IF NOT EXISTS RoutePointsRoute ON RoutePoints (routeId);
CREATE INDEX IF NOT EXISTS RoutesUserStart ON Routes (userId, startTime);
