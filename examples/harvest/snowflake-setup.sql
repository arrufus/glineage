-- Sets up a Snowflake account for the GLineage harvester. Run it once, as ACCOUNTADMIN, in a worksheet or SnowSQL.
--
-- It creates a role that can read the account's access history and query history and nothing else, an extra-small
-- warehouse that suspends after a minute, and a service user that signs in with a key pair only. The harvester runs
-- one query per hour of history.
--
-- Before running it, make a key pair where the harvester runs, and paste the public key below:
--   openssl genrsa 2048 | openssl pkcs8 -topk8 -v2 aes-256-cbc -inform PEM -out harvester.p8
--   openssl rsa -in harvester.p8 -pubout -out harvester.pub
-- Keep harvester.p8 readable by the harvester alone. Its passphrase goes in an environment variable, never in a file.
-- Access history needs Enterprise edition or higher.

USE ROLE ACCOUNTADMIN;

CREATE ROLE IF NOT EXISTS GLINEAGE_HARVESTER
  COMMENT = 'Reads access history and query history for the GLineage harvester';

-- One read-only SNOWFLAKE database role covers both ACCOUNT_USAGE.ACCESS_HISTORY and ACCOUNT_USAGE.QUERY_HISTORY.
GRANT DATABASE ROLE SNOWFLAKE.GOVERNANCE_VIEWER TO ROLE GLINEAGE_HARVESTER;

CREATE WAREHOUSE IF NOT EXISTS GLINEAGE_XS
  WAREHOUSE_SIZE = XSMALL
  AUTO_SUSPEND = 60
  AUTO_RESUME = TRUE
  INITIALLY_SUSPENDED = TRUE
  STATEMENT_TIMEOUT_IN_SECONDS = 900
  COMMENT = 'The GLineage harvester''s queries of access history';
GRANT USAGE ON WAREHOUSE GLINEAGE_XS TO ROLE GLINEAGE_HARVESTER;

-- A service user has no password and can't sign in through a browser.
CREATE USER IF NOT EXISTS GLINEAGE_HARVESTER
  TYPE = SERVICE
  DEFAULT_ROLE = GLINEAGE_HARVESTER
  DEFAULT_WAREHOUSE = GLINEAGE_XS
  RSA_PUBLIC_KEY = '<the contents of harvester.pub, without its BEGIN and END lines>'
  COMMENT = 'The GLineage harvester';
GRANT ROLE GLINEAGE_HARVESTER TO USER GLINEAGE_HARVESTER;

-- Check: this should return a row once the account has run a query in the last day.
USE ROLE GLINEAGE_HARVESTER;
USE WAREHOUSE GLINEAGE_XS;
SELECT query_id FROM snowflake.account_usage.access_history
 WHERE query_start_time > DATEADD(day, -1, CURRENT_TIMESTAMP()) LIMIT 1;
