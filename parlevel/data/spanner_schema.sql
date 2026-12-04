CREATE TABLE Planners (
  PlannerId STRING(20) NOT NULL,
  DisplayName STRING(100) NOT NULL,
  CategoryGroup STRING(100) NOT NULL,
) PRIMARY KEY (PlannerId);

CREATE TABLE Vendors (
  VendorCode STRING(20) NOT NULL,
  LeadTimeDays INT64 NOT NULL,
  MinOrderCases INT64 NOT NULL,
  OrderDays STRING(40) NOT NULL,
  Simulated BOOL NOT NULL,
) PRIMARY KEY (VendorCode);

CREATE TABLE Items (
  ItemNumber STRING(20) NOT NULL,
  ItemName STRING(200),
  Category STRING(100),
  VendorCode STRING(20) NOT NULL,
  PlannerId STRING(20) NOT NULL,
  BottlesPerCase INT64 NOT NULL,
  CasePackMultiple INT64 NOT NULL,
  UnitCost NUMERIC,
) PRIMARY KEY (ItemNumber);

CREATE INDEX ItemsByPlanner ON Items(PlannerId, Category);

CREATE TABLE StockPositions (
  ItemNumber STRING(20) NOT NULL,
  OnHandCases FLOAT64 NOT NULL,
  OnOrderCases FLOAT64 NOT NULL,
  AvgWeeklyCases FLOAT64 NOT NULL,
  WeeksOfCover FLOAT64,
  Simulated BOOL NOT NULL,
  UpdatedAt TIMESTAMP NOT NULL OPTIONS (allow_commit_timestamp = true),
) PRIMARY KEY (ItemNumber);

CREATE TABLE PurchaseOrders (
  OrderId STRING(64) NOT NULL,
  PlannerId STRING(20) NOT NULL,
  VendorCode STRING(20) NOT NULL,
  ItemNumber STRING(20) NOT NULL,
  Cases INT64 NOT NULL,
  UnitCost NUMERIC,
  Status STRING(10) NOT NULL,
  CreatedAt TIMESTAMP NOT NULL OPTIONS (allow_commit_timestamp = true),
  DecidedAt TIMESTAMP OPTIONS (allow_commit_timestamp = true),
  CONSTRAINT StatusIsKnown CHECK (Status IN ('DRAFT', 'APPROVED', 'REJECTED')),
  CONSTRAINT CasesArePositive CHECK (Cases > 0),
) PRIMARY KEY (OrderId);

CREATE INDEX PurchaseOrdersByVendorStatus ON PurchaseOrders(VendorCode, Status);

CREATE TABLE RiskSignals (
  ItemNumber STRING(20) NOT NULL,
  EventTime TIMESTAMP NOT NULL,
  Score FLOAT64 NOT NULL,
  Reason STRING(300),
  ModelVersion STRING(60) NOT NULL,
) PRIMARY KEY (ItemNumber, EventTime DESC);

CREATE INDEX RiskSignalsByScore ON RiskSignals(Score DESC);

CREATE TABLE ApprovalLog (
  OrderId STRING(64) NOT NULL,
  DecidedAt TIMESTAMP NOT NULL OPTIONS (allow_commit_timestamp = true),
  DecidedBy STRING(100) NOT NULL,
  Decision STRING(10) NOT NULL,
  Reason STRING(500),
  EvidenceHash STRING(64) NOT NULL,
  CONSTRAINT DecisionIsKnown CHECK (Decision IN ('APPROVED', 'REJECTED')),
) PRIMARY KEY (OrderId, DecidedAt);
