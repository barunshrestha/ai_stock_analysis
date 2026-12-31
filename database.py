import os
import pandas as pd
import json

from sqlalchemy import create_engine, Column, String, Float, DateTime, Integer, Text, UniqueConstraint, ForeignKey, Boolean
from sqlalchemy.orm import relationship
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker
from datetime import datetime
import logging
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

Base = declarative_base()

class StockData(Base):
    __tablename__ = 'stock_data'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    symbol = Column(String(10), nullable=False)
    date = Column(DateTime, nullable=False)
    open_price = Column(Float)
    high_price = Column(Float)
    low_price = Column(Float)
    close_price = Column(Float)
    volume = Column(Integer)
    created_at = Column(DateTime, default=datetime.utcnow)

class StockInfo(Base):
    __tablename__ = 'stock_info'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    symbol = Column(String(10), nullable=False, unique=True)
    company_name = Column(String(255))
    sector = Column(String(100))
    industry = Column(String(100))
    market_cap = Column(Float)
    pe_ratio = Column(Float)
    dividend_yield = Column(Float)
    country = Column(String(50))
    currency = Column(String(10))
    exchange = Column(String(50))
    website = Column(String(255))
    business_summary = Column(Text)
    updated_at = Column(DateTime, default=datetime.utcnow)

class EarningsData(Base):
    __tablename__ = 'earnings_data'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    symbol = Column(String(10), nullable=False)
    year = Column(Integer, nullable=False)
    earnings_per_share = Column(Float)
    created_at = Column(DateTime, default=datetime.utcnow)

class IncomeStatement(Base):
    __tablename__ = 'income_statement'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    symbol = Column(String(10), nullable=False)
    date = Column(DateTime, nullable=False)
    line_item = Column(String(255), nullable=False)
    value = Column(Float)
    created_at = Column(DateTime, default=datetime.utcnow)

class BalanceSheet(Base):
    __tablename__ = 'balance_sheet'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    symbol = Column(String(10), nullable=False)
    date = Column(DateTime, nullable=False)
    line_item = Column(String(255), nullable=False)
    value = Column(Float)
    created_at = Column(DateTime, default=datetime.utcnow)

class CashFlowStatement(Base):
    __tablename__ = 'cash_flow_statement'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    symbol = Column(String(10), nullable=False)
    date = Column(DateTime, nullable=False)
    line_item = Column(String(255), nullable=False)
    value = Column(Float)
    created_at = Column(DateTime, default=datetime.utcnow)

class User(Base):
    """App user, keyed by the identity provider's (Clerk) user id."""
    __tablename__ = 'users'

    id = Column(String(64), primary_key=True)
    email = Column(String(320))
    role = Column(String(20), nullable=False, default='user')
    created_at = Column(DateTime, default=datetime.utcnow)
    last_seen_at = Column(DateTime, default=datetime.utcnow)


class PortfolioBucket(Base):
    """Named portfolio container (user can have multiple)."""
    __tablename__ = 'portfolio_buckets'
    __table_args__ = (UniqueConstraint('user_id', 'name', name='uq_portfolio_bucket_user_name'),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String(64), ForeignKey('users.id', ondelete='CASCADE'), index=True)
    name = Column(String(100), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    holdings = relationship('Portfolio', back_populates='bucket', cascade='all, delete-orphan')


class Portfolio(Base):
    __tablename__ = 'portfolio'
    __table_args__ = (UniqueConstraint('portfolio_id', 'symbol', name='uq_portfolio_bucket_symbol'),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    portfolio_id = Column(Integer, ForeignKey('portfolio_buckets.id', ondelete='CASCADE'), nullable=False)
    symbol = Column(String(10), nullable=False)
    added_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    bucket = relationship('PortfolioBucket', back_populates='holdings')


class StockIndustry(Base):
    """Admin-managed stock-to-industry assignments. A stock can belong to multiple industries."""
    __table_args__ = (UniqueConstraint('symbol', 'industry', name='uq_stock_industry'),)
    __tablename__ = 'stock_industry'

    id = Column(Integer, primary_key=True, autoincrement=True)
    symbol = Column(String(20), nullable=False)
    industry = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)


class OptionsTrade(Base):
    """Options trade journal entry (parent)."""
    __tablename__ = 'options_trades'

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String(64), ForeignKey('users.id', ondelete='CASCADE'), index=True)
    status = Column(String(20), nullable=False, default='open')
    strategy_type = Column(String(40), nullable=False)
    ticker = Column(String(10), nullable=False)
    broker = Column(String(40))
    executed_at = Column(DateTime, nullable=False)
    expiration_date = Column(DateTime, nullable=False)
    contracts = Column(Integer, nullable=False)
    net_credit_debit = Column(Float, nullable=False)
    collateral_required = Column(Float, nullable=False)
    collateral_override = Column(Float)
    notes = Column(Text)
    metrics_json = Column(Text)
    advisory_json = Column(Text)
    closed_at = Column(DateTime)
    close_net_per_contract = Column(Float)
    realized_pnl = Column(Float)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    legs = relationship('OptionsLeg', back_populates='trade', cascade='all, delete-orphan')


class OptionsLeg(Base):
    """Individual leg of an options trade."""
    __tablename__ = 'options_legs'

    id = Column(Integer, primary_key=True, autoincrement=True)
    trade_id = Column(Integer, ForeignKey('options_trades.id', ondelete='CASCADE'), nullable=False)
    leg_index = Column(Integer, nullable=False)
    option_type = Column(String(10), nullable=False)
    side = Column(String(20), nullable=False)
    strike = Column(Float, nullable=False)
    premium_per_contract = Column(Float, nullable=False)
    expiration_date = Column(DateTime)

    trade = relationship('OptionsTrade', back_populates='legs')


class CspScan(Base):
    """Latest cash-secured put scan for one user and ticker."""
    __tablename__ = 'csp_scans'
    __table_args__ = (UniqueConstraint('user_id', 'ticker', name='uq_csp_scan_user_ticker'),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String(64), ForeignKey('users.id', ondelete='CASCADE'), index=True)
    ticker = Column(String(10), nullable=False)
    scanned_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    spot = Column(Float)
    filters_json = Column(Text, nullable=False, default='{}')
    results_json = Column(Text, nullable=False, default='[]')
    match_count = Column(Integer, nullable=False, default=0)


class CcScan(Base):
    """Latest covered-call scan for one user and ticker."""
    __tablename__ = 'cc_scans'
    __table_args__ = (UniqueConstraint('user_id', 'ticker', name='uq_cc_scan_user_ticker'),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String(64), ForeignKey('users.id', ondelete='CASCADE'), index=True)
    ticker = Column(String(10), nullable=False)
    mode = Column(String(20), nullable=False, default='classic')
    earnings_date = Column(String(10))
    scanned_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    spot = Column(Float)
    filters_json = Column(Text, nullable=False, default='{}')
    results_json = Column(Text, nullable=False, default='[]')
    match_count = Column(Integer, nullable=False, default=0)


class CspRiskProfile(Base):
    """Named cash-secured put filter set owned by one user."""
    __tablename__ = 'csp_risk_profiles'
    __table_args__ = (UniqueConstraint('user_id', 'name', name='uq_csp_profile_user_name'),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String(64), ForeignKey('users.id', ondelete='CASCADE'), index=True)
    name = Column(String(40), nullable=False)
    filters_json = Column(Text, nullable=False, default='{}')
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class CcRiskProfile(Base):
    """Named covered-call filter set owned by one user."""
    __tablename__ = 'cc_risk_profiles'
    __table_args__ = (UniqueConstraint('user_id', 'name', name='uq_cc_profile_user_name'),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String(64), ForeignKey('users.id', ondelete='CASCADE'), index=True)
    name = Column(String(40), nullable=False)
    filters_json = Column(Text, nullable=False, default='{}')
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class CcAccount(Base):
    """Brokerage account that holds shares behind covered calls."""
    __tablename__ = 'cc_accounts'
    __table_args__ = (UniqueConstraint('user_id', 'name', name='uq_cc_account_user_name'),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String(64), ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    name = Column(String(100), nullable=False)
    account_type = Column(String(20), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)


class CcHolding(Base):
    """Shares of one symbol in one account. Coverage is checked against this row."""
    __tablename__ = 'cc_holdings'
    __table_args__ = (UniqueConstraint('account_id', 'symbol', name='uq_cc_holding_account_symbol'),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String(64), ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    account_id = Column(Integer, ForeignKey('cc_accounts.id', ondelete='CASCADE'), nullable=False)
    symbol = Column(String(10), nullable=False)
    shares_owned = Column(Float, nullable=False)
    cost_basis = Column(Float, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class CcRollChain(Base):
    """One covered call and every call it was rolled into."""
    __tablename__ = 'cc_roll_chains'

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String(64), ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    holding_id = Column(Integer, ForeignKey('cc_holdings.id', ondelete='CASCADE'), nullable=False, index=True)
    goal = Column(String(20), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)


class CcChainLink(Base):
    """Ties a journal trade to its place in a roll chain. Fees are total dollars."""
    __tablename__ = 'cc_chain_links'
    __table_args__ = (UniqueConstraint('chain_id', 'sequence', name='uq_cc_link_chain_sequence'),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    chain_id = Column(Integer, ForeignKey('cc_roll_chains.id', ondelete='CASCADE'), nullable=False, index=True)
    trade_id = Column(Integer, ForeignKey('options_trades.id', ondelete='CASCADE'), nullable=False, unique=True)
    sequence = Column(Integer, nullable=False, default=0)
    previous_link_id = Column(Integer, ForeignKey('cc_chain_links.id', ondelete='SET NULL'))
    open_fees = Column(Float, nullable=False, default=0.0)
    close_fees = Column(Float, nullable=False, default=0.0)


class CcReviewAlert(Base):
    """A review alert, stored once per trade and trigger."""
    __tablename__ = 'cc_review_alerts'
    __table_args__ = (UniqueConstraint('trade_id', 'trigger', name='uq_cc_alert_trade_trigger'),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String(64), ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    trade_id = Column(Integer, ForeignKey('options_trades.id', ondelete='CASCADE'), nullable=False)
    trigger = Column(String(30), nullable=False)
    label = Column(String(60), nullable=False)
    reason = Column(Text, nullable=False)
    first_seen_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    dismissed_at = Column(DateTime)


class CcRollProfile(Base):
    """Named roll filter set owned by one user."""
    __tablename__ = 'cc_roll_profiles'
    __table_args__ = (UniqueConstraint('user_id', 'name', name='uq_cc_roll_profile_user_name'),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String(64), ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    name = Column(String(40), nullable=False)
    filters_json = Column(Text, nullable=False, default='{}')
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class CspAccountCash(Base):
    """Cash in a brokerage account. `cash_available` excludes cash already securing open puts."""
    __tablename__ = 'csp_account_cash'

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String(64), ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    account_id = Column(Integer, ForeignKey('cc_accounts.id', ondelete='CASCADE'), nullable=False, unique=True)
    cash_available = Column(Float, nullable=False, default=0.0)
    account_value = Column(Float)
    updated_at = Column(DateTime, default=datetime.utcnow)


class CspRollChain(Base):
    """One short put and every put it was rolled into."""
    __tablename__ = 'csp_roll_chains'

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String(64), ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    account_id = Column(Integer, ForeignKey('cc_accounts.id', ondelete='CASCADE'), nullable=False, index=True)
    wants_to_own = Column(Boolean, nullable=False, default=True)
    max_purchase_price = Column(Float)
    created_at = Column(DateTime, default=datetime.utcnow)


class CspChainLink(Base):
    """Ties a journal trade to its place in a put roll chain. Fees are total dollars."""
    __tablename__ = 'csp_chain_links'
    __table_args__ = (UniqueConstraint('chain_id', 'sequence', name='uq_csp_link_chain_sequence'),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    chain_id = Column(Integer, ForeignKey('csp_roll_chains.id', ondelete='CASCADE'), nullable=False, index=True)
    trade_id = Column(Integer, ForeignKey('options_trades.id', ondelete='CASCADE'), nullable=False, unique=True)
    sequence = Column(Integer, nullable=False, default=0)
    previous_link_id = Column(Integer, ForeignKey('csp_chain_links.id', ondelete='SET NULL'))
    roll_kind = Column(String(20))
    open_fees = Column(Float, nullable=False, default=0.0)
    close_fees = Column(Float, nullable=False, default=0.0)


class CspReviewAlert(Base):
    """A put review alert, stored once per trade and trigger."""
    __tablename__ = 'csp_review_alerts'
    __table_args__ = (UniqueConstraint('trade_id', 'trigger', name='uq_csp_alert_trade_trigger'),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String(64), ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    trade_id = Column(Integer, ForeignKey('options_trades.id', ondelete='CASCADE'), nullable=False)
    trigger = Column(String(30), nullable=False)
    label = Column(String(60), nullable=False)
    reason = Column(Text, nullable=False)
    first_seen_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    dismissed_at = Column(DateTime)


class CspRollProfile(Base):
    """Named put roll filter set owned by one user."""
    __tablename__ = 'csp_roll_profiles'
    __table_args__ = (UniqueConstraint('user_id', 'name', name='uq_csp_roll_profile_user_name'),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String(64), ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    name = Column(String(40), nullable=False)
    filters_json = Column(Text, nullable=False, default='{}')
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class RollGuardError(ValueError):
    """A journal change would break a linked covered-call position."""


class TickerAnalysisNote(Base):
    """User analysis notes keyed by ticker + note type (e.g. liquidity)."""
    __tablename__ = 'ticker_analysis_notes'
    __table_args__ = (UniqueConstraint('user_id', 'ticker', 'note_key', name='uq_ticker_note_user_key'),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String(64), ForeignKey('users.id', ondelete='CASCADE'), index=True)
    ticker = Column(String(10), nullable=False)
    note_key = Column(String(40), nullable=False)
    content = Column(Text, nullable=False, default='')
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class AiAnalysisCache(Base):
    """Cached LLM/Gemini analysis memos keyed by ticker + analysis type."""
    __tablename__ = 'ai_analysis_cache'
    __table_args__ = (UniqueConstraint('ticker', 'analysis_type', name='uq_ai_cache_ticker_type'),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    ticker = Column(String(10), nullable=False)
    analysis_type = Column(String(40), nullable=False)
    model = Column(String(80), nullable=True)
    markdown = Column(Text, nullable=False, default='')
    structured_json = Column(Text, nullable=True)
    metrics_json = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class DatabaseManager:
    def __init__(self):
        self.database_url = os.getenv('DATABASE_URL')
        if not self.database_url:
            raise ValueError("DATABASE_URL environment variable not found")
        
        self.engine = create_engine(self.database_url)
        self.SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=self.engine)
        
        # Create tables
        self.create_tables()
    
    def create_tables(self):
        """Create all database tables"""
        try:
            Base.metadata.create_all(bind=self.engine)
            self._migrate_portfolio_buckets()
            self._migrate_user_ownership()
            logger.info("Database tables created successfully")
        except Exception as e:
            logger.error(f"Error creating database tables: {e}")
            raise

    def _migrate_portfolio_buckets(self):
        """Upgrade legacy single-portfolio schema to named portfolio buckets."""
        from sqlalchemy import inspect, text

        insp = inspect(self.engine)
        if 'portfolio' not in insp.get_table_names():
            return

        cols = {c['name'] for c in insp.get_columns('portfolio')}
        if 'portfolio_id' in cols:
            return

        logger.info("Migrating portfolio table to multi-portfolio schema…")
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS portfolio_buckets (
                        id SERIAL PRIMARY KEY,
                        name VARCHAR(100) NOT NULL UNIQUE,
                        created_at TIMESTAMP DEFAULT NOW(),
                        updated_at TIMESTAMP DEFAULT NOW()
                    )
                    """
                )
            )
            conn.execute(text("INSERT INTO portfolio_buckets (name) VALUES ('My Portfolio')"))
            conn.execute(text("ALTER TABLE portfolio ADD COLUMN portfolio_id INTEGER"))
            conn.execute(text("UPDATE portfolio SET portfolio_id = 1 WHERE portfolio_id IS NULL"))
            conn.execute(text("ALTER TABLE portfolio ALTER COLUMN portfolio_id SET NOT NULL"))
            conn.execute(
                text(
                    """
                    ALTER TABLE portfolio
                    ADD CONSTRAINT fk_portfolio_bucket
                    FOREIGN KEY (portfolio_id) REFERENCES portfolio_buckets(id) ON DELETE CASCADE
                    """
                )
            )
            conn.execute(text("ALTER TABLE portfolio DROP CONSTRAINT IF EXISTS portfolio_symbol_key"))
            conn.execute(
                text(
                    """
                    CREATE UNIQUE INDEX IF NOT EXISTS uq_portfolio_bucket_symbol
                    ON portfolio (portfolio_id, symbol)
                    """
                )
            )
        logger.info("Portfolio migration complete")

    # Tables whose rows belong to a single user.
    _USER_OWNED_TABLES = (
        'portfolio_buckets',
        'options_trades',
        'ticker_analysis_notes',
        'csp_scans',
        'csp_risk_profiles',
        'cc_scans',
        'cc_risk_profiles',
        'cc_accounts',
        'cc_holdings',
        'cc_roll_chains',
        'cc_review_alerts',
        'cc_roll_profiles',
        'csp_account_cash',
        'csp_roll_chains',
        'csp_review_alerts',
        'csp_roll_profiles',
    )

    def _migrate_user_ownership(self):
        """Idempotent upgrade to per-user rows; rows with NULL user_id stay invisible to every user."""
        from sqlalchemy import text

        with self.engine.begin() as conn:
            for table in self._USER_OWNED_TABLES:
                conn.execute(text(
                    f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS user_id VARCHAR(64) "
                    f"REFERENCES users(id) ON DELETE CASCADE"
                ))
                conn.execute(text(f"CREATE INDEX IF NOT EXISTS ix_{table}_user_id ON {table} (user_id)"))

            conn.execute(text("ALTER TABLE portfolio_buckets DROP CONSTRAINT IF EXISTS portfolio_buckets_name_key"))
            conn.execute(text(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_portfolio_bucket_user_name ON portfolio_buckets (user_id, name)"
            ))
            conn.execute(text("ALTER TABLE ticker_analysis_notes DROP CONSTRAINT IF EXISTS uq_ticker_note_key"))
            conn.execute(text(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_ticker_note_user_key "
                "ON ticker_analysis_notes (user_id, ticker, note_key)"
            ))

        self._assign_legacy_rows()

    def _assign_legacy_rows(self):
        """Give pre-auth rows to LEGACY_OWNER_USER_ID so the original owner keeps their data."""
        from sqlalchemy import text

        owner_id = os.getenv('LEGACY_OWNER_USER_ID', '').strip()
        if not owner_id:
            return
        with self.engine.begin() as conn:
            conn.execute(
                text("INSERT INTO users (id, role, created_at, last_seen_at) VALUES (:id, 'user', NOW(), NOW()) "
                     "ON CONFLICT (id) DO NOTHING"),
                {'id': owner_id},
            )
            for table in self._USER_OWNED_TABLES:
                result = conn.execute(
                    text(f"UPDATE {table} SET user_id = :id WHERE user_id IS NULL"), {'id': owner_id}
                )
                if result.rowcount:
                    logger.info("Assigned %s legacy %s rows to owner", result.rowcount, table)

    # ---------- Users ----------

    def upsert_user(self, user_id: str, email: str | None, make_admin: bool = False) -> dict:
        """Create the user on first sight; refresh email/last_seen. Admin is granted, never revoked, here."""
        from sqlalchemy.exc import IntegrityError

        try:
            return self._upsert_user_once(user_id, email, make_admin)
        except IntegrityError:
            # A concurrent first request inserted the row; the retry takes the update path.
            return self._upsert_user_once(user_id, email, make_admin)

    def _upsert_user_once(self, user_id: str, email: str | None, make_admin: bool) -> dict:
        session = self.get_session()
        try:
            user = session.query(User).filter(User.id == user_id).first()
            now = datetime.utcnow()
            if user is None:
                user = User(id=user_id, email=email, role='admin' if make_admin else 'user',
                            created_at=now, last_seen_at=now)
                session.add(user)
            else:
                if email and user.email != email:
                    user.email = email
                if make_admin and user.role != 'admin':
                    user.role = 'admin'
                user.last_seen_at = now
            session.commit()
            return {'id': user.id, 'email': user.email, 'role': user.role}
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()
    
    def get_session(self):
        """Get a database session"""
        return self.SessionLocal()
    
    def save_stock_data(self, symbol, hist_data):
        """Save historical stock data to database"""
        session = self.get_session()
        try:
            # Clear existing data for this symbol
            session.query(StockData).filter(StockData.symbol == symbol).delete()
            
            # Prepare batch insert data
            batch_data = []
            for date, row in hist_data.iterrows():
                batch_data.append({
                    'symbol': symbol,
                    'date': date,
                    'open_price': float(row['Open']),
                    'high_price': float(row['High']),
                    'low_price': float(row['Low']),
                    'close_price': float(row['Close']),
                    'volume': int(row['Volume']),
                    'created_at': datetime.utcnow()
                })
            
            # Insert in batches of 100 to avoid parameter limit
            batch_size = 100
            for i in range(0, len(batch_data), batch_size):
                batch = batch_data[i:i + batch_size]
                session.bulk_insert_mappings(StockData, batch)
            
            session.commit()
            logger.info(f"Saved {len(hist_data)} records for {symbol}")
            return True
        except Exception as e:
            session.rollback()
            logger.error(f"Error saving stock data: {e}")
            return False
        finally:
            session.close()
    
    def save_stock_info(self, symbol, info):
        """Save stock company information to database"""
        session = self.get_session()
        try:
            # Check if record exists
            existing = session.query(StockInfo).filter(StockInfo.symbol == symbol).first()
            
            if existing:
                # Delete and recreate to avoid column assignment issues
                session.delete(existing)
                session.flush()
            
            # Create new record
            stock_info = StockInfo(
                symbol=symbol,
                company_name=info.get('longName', ''),
                sector=info.get('sector', ''),
                industry=info.get('industry', ''),
                market_cap=info.get('marketCap'),
                pe_ratio=info.get('trailingPE'),
                dividend_yield=info.get('dividendYield'),
                country=info.get('country', ''),
                currency=info.get('currency', ''),
                exchange=info.get('exchange', ''),
                website=info.get('website', ''),
                business_summary=info.get('longBusinessSummary', '')
            )
            session.add(stock_info)
            
            session.commit()
            logger.info(f"Saved stock info for {symbol}")
            return True
        except Exception as e:
            session.rollback()
            logger.error(f"Error saving stock info: {e}")
            return False
        finally:
            session.close()
    
    def save_earnings_data(self, symbol, earnings_data):
        """Save earnings data to database"""
        if earnings_data is None or earnings_data.empty:
            return True
            
        session = self.get_session()
        try:
            # Clear existing earnings data for this symbol
            session.query(EarningsData).filter(EarningsData.symbol == symbol).delete()
            
            # Insert new earnings data
            for year, row in earnings_data.iterrows():
                earnings = EarningsData(
                    symbol=symbol,
                    year=year,
                    earnings_per_share=row['Earnings']
                )
                session.add(earnings)
            
            session.commit()
            logger.info(f"Saved earnings data for {symbol}")
            return True
        except Exception as e:
            session.rollback()
            logger.error(f"Error saving earnings data: {e}")
            return False
        finally:
            session.close()
    
    def get_stock_data(self, symbol, limit=None):
        """Retrieve historical stock data from database"""
        session = self.get_session()
        try:
            query = session.query(StockData).filter(StockData.symbol == symbol).order_by(StockData.date.desc())
            if limit:
                query = query.limit(limit)
            
            records = query.all()
            
            if not records:
                return None
            
            # Convert to DataFrame
            data = []
            for record in records:
                data.append({
                    'Date': record.date,
                    'Open': record.open_price,
                    'High': record.high_price,
                    'Low': record.low_price,
                    'Close': record.close_price,
                    'Volume': record.volume
                })
            
            df = pd.DataFrame(data)
            df.set_index('Date', inplace=True)
            df.sort_index(inplace=True)
            return df
        except Exception as e:
            logger.error(f"Error retrieving stock data: {e}")
            return None
        finally:
            session.close()
    
    def get_stock_info(self, symbol):
        """Retrieve stock company information from database"""
        session = self.get_session()
        try:
            record = session.query(StockInfo).filter(StockInfo.symbol == symbol).first()
            if not record:
                return None
            
            return {
                'longName': record.company_name,
                'sector': record.sector,
                'industry': record.industry,
                'marketCap': record.market_cap,
                'trailingPE': record.pe_ratio,
                'dividendYield': record.dividend_yield,
                'country': record.country,
                'currency': record.currency,
                'exchange': record.exchange,
                'website': record.website,
                'longBusinessSummary': record.business_summary
            }
        except Exception as e:
            logger.error(f"Error retrieving stock info: {e}")
            return None
        finally:
            session.close()
    
    def get_earnings_data(self, symbol):
        """Retrieve earnings data from database"""
        session = self.get_session()
        try:
            records = session.query(EarningsData).filter(EarningsData.symbol == symbol).order_by(EarningsData.year).all()
            
            if not records:
                return None
            
            data = []
            for record in records:
                data.append({
                    'Year': record.year,
                    'Earnings': record.earnings_per_share
                })
            
            df = pd.DataFrame(data)
            df.set_index('Year', inplace=True)
            return df
        except Exception as e:
            logger.error(f"Error retrieving earnings data: {e}")
            return None
        finally:
            session.close()
    
    def get_all_symbols(self):
        """Get all stock symbols stored in database"""
        session = self.get_session()
        try:
            symbols = session.query(StockInfo.symbol).distinct().all()
            return [symbol[0] for symbol in symbols]
        except Exception as e:
            logger.error(f"Error retrieving symbols: {e}")
            return []
        finally:
            session.close()

    def get_all_industries(self):
        """Get distinct industry names from stock_info (non-null, non-empty)."""
        session = self.get_session()
        try:
            rows = (
                session.query(StockInfo.industry)
                .filter(StockInfo.industry.isnot(None), StockInfo.industry != "")
                .distinct()
                .order_by(StockInfo.industry)
                .all()
            )
            return [r[0] for r in rows]
        except Exception as e:
            logger.error(f"Error retrieving industries: {e}")
            return []
        finally:
            session.close()

    def get_stocks_by_industry(self, industry):
        """Get list of (symbol, company_name, sector) for a given industry."""
        session = self.get_session()
        try:
            rows = (
                session.query(StockInfo.symbol, StockInfo.company_name, StockInfo.sector)
                .filter(StockInfo.industry == industry)
                .order_by(StockInfo.symbol)
                .all()
            )
            return [{"symbol": r[0], "company_name": r[1] or r[0], "sector": r[2] or "N/A"} for r in rows]
        except Exception as e:
            logger.error(f"Error retrieving stocks by industry: {e}")
            return []
        finally:
            session.close()

    def get_industries_with_stocks(self):
        """Get dict mapping industry -> list of {symbol, company_name, sector} for all industries."""
        session = self.get_session()
        try:
            rows = (
                session.query(StockInfo.industry, StockInfo.symbol, StockInfo.company_name, StockInfo.sector)
                .filter(StockInfo.industry.isnot(None), StockInfo.industry != "")
                .order_by(StockInfo.industry, StockInfo.symbol)
                .all()
            )
            result = {}
            for industry, symbol, company_name, sector in rows:
                if industry not in result:
                    result[industry] = []
                result[industry].append({
                    "symbol": symbol,
                    "company_name": company_name or symbol,
                    "sector": sector or "N/A",
                })
            return result
        except Exception as e:
            logger.error(f"Error retrieving industries with stocks: {e}")
            return {}
        finally:
            session.close()

    # ---------- Admin: stock_industry (By Industry page) ----------
    def admin_get_all_industries(self):
        """Distinct industry names from stock_industry table (admin-managed)."""
        session = self.get_session()
        try:
            rows = (
                session.query(StockIndustry.industry)
                .distinct()
                .order_by(StockIndustry.industry)
                .all()
            )
            return [r[0] for r in rows]
        except Exception as e:
            logger.error(f"Error retrieving admin industries: {e}")
            return []
        finally:
            session.close()

    def admin_get_industries_with_stocks(self):
        """Dict industry -> list of {symbol, company_name} from stock_industry. company_name from stock_info if available."""
        session = self.get_session()
        try:
            rows = (
                session.query(StockIndustry.symbol, StockIndustry.industry)
                .order_by(StockIndustry.industry, StockIndustry.symbol)
                .all()
            )
            result = {}
            for symbol, industry in rows:
                if industry not in result:
                    result[industry] = []
                # Resolve display name from stock_info if present
                info = session.query(StockInfo.company_name).filter(StockInfo.symbol == symbol).first()
                name = (info[0] or symbol) if info else symbol
                result[industry].append({"symbol": symbol, "company_name": name})
            return result
        except Exception as e:
            logger.error(f"Error retrieving admin industries with stocks: {e}")
            return {}
        finally:
            session.close()

    def admin_get_stocks_by_industry(self, industry):
        """List of {symbol, company_name} for an industry from admin table (for sidebar filter)."""
        session = self.get_session()
        try:
            rows = (
                session.query(StockIndustry.symbol)
                .filter(StockIndustry.industry == industry)
                .order_by(StockIndustry.symbol)
                .all()
            )
            out = []
            for (symbol,) in rows:
                info = session.query(StockInfo.company_name).filter(StockInfo.symbol == symbol).first()
                name = (info[0] or symbol) if info else symbol
                out.append({"symbol": symbol, "company_name": name})
            return out
        except Exception as e:
            logger.error(f"Error in admin_get_stocks_by_industry: {e}")
            return []
        finally:
            session.close()

    def admin_get_industries_for_stock(self, symbol):
        """List of industries this symbol is assigned to (admin table)."""
        session = self.get_session()
        try:
            rows = (
                session.query(StockIndustry.industry)
                .filter(StockIndustry.symbol == symbol)
                .order_by(StockIndustry.industry)
                .all()
            )
            return [r[0] for r in rows]
        except Exception as e:
            logger.error(f"Error retrieving industries for stock: {e}")
            return []
        finally:
            session.close()

    def admin_add_stock_to_industry(self, symbol, industry):
        """Add (symbol, industry). Idempotent if already present. Returns (True, None) or (False, error_msg)."""
        symbol = (symbol or "").strip().upper()
        industry = (industry or "").strip()
        if not symbol or not industry:
            return False, "Symbol and industry are required."
        session = self.get_session()
        try:
            existing = (
                session.query(StockIndustry)
                .filter(StockIndustry.symbol == symbol, StockIndustry.industry == industry)
                .first()
            )
            if existing:
                return True, None
            rec = StockIndustry(symbol=symbol, industry=industry)
            session.add(rec)
            session.commit()
            logger.info(f"Admin: added {symbol} to industry {industry}")
            return True, None
        except Exception as e:
            session.rollback()
            logger.error(f"Error adding stock to industry: {e}")
            return False, str(e)
        finally:
            session.close()

    def admin_remove_stock_from_industry(self, symbol, industry):
        """Remove one (symbol, industry) assignment. Returns (True, None) or (False, error_msg)."""
        session = self.get_session()
        try:
            session.query(StockIndustry).filter(
                StockIndustry.symbol == symbol,
                StockIndustry.industry == industry,
            ).delete()
            session.commit()
            logger.info(f"Admin: removed {symbol} from industry {industry}")
            return True, None
        except Exception as e:
            session.rollback()
            logger.error(f"Error removing stock from industry: {e}")
            return False, str(e)
        finally:
            session.close()

    def admin_remove_stock_from_all_industries(self, symbol):
        """Remove symbol from all industries in admin table. Returns (True, None) or (False, error_msg)."""
        session = self.get_session()
        try:
            session.query(StockIndustry).filter(StockIndustry.symbol == symbol).delete()
            session.commit()
            logger.info(f"Admin: removed {symbol} from all industries")
            return True, None
        except Exception as e:
            session.rollback()
            logger.error(f"Error removing stock from all industries: {e}")
            return False, str(e)
        finally:
            session.close()

    def admin_set_stock_industries(self, symbol, industry_list):
        """Set industries for symbol: replace all current assignments with the given list. Returns (True, None) or (False, error_msg)."""
        symbol = (symbol or "").strip().upper()
        industries = [(i or "").strip() for i in (industry_list or []) if (i or "").strip()]
        session = self.get_session()
        try:
            session.query(StockIndustry).filter(StockIndustry.symbol == symbol).delete()
            for ind in industries:
                session.add(StockIndustry(symbol=symbol, industry=ind))
            session.commit()
            logger.info(f"Admin: set industries for {symbol} to {industries}")
            return True, None
        except Exception as e:
            session.rollback()
            logger.error(f"Error setting stock industries: {e}")
            return False, str(e)
        finally:
            session.close()

    def save_financial_statements(self, symbol, financials):
        """Save financial statements data to database"""
        if not financials:
            return True
            
        session = self.get_session()
        try:
            # Clear existing financial data for this symbol
            session.query(IncomeStatement).filter(IncomeStatement.symbol == symbol).delete()
            session.query(BalanceSheet).filter(BalanceSheet.symbol == symbol).delete()
            session.query(CashFlowStatement).filter(CashFlowStatement.symbol == symbol).delete()
            
            # Save Income Statement
            if financials.get('income_stmt') is not None and not financials['income_stmt'].empty:
                income_data = []
                for line_item in financials['income_stmt'].index:
                    for date_col in financials['income_stmt'].columns:
                        value = financials['income_stmt'].loc[line_item, date_col]
                        if pd.notna(value):
                            income_data.append({
                                'symbol': symbol,
                                'date': date_col,
                                'line_item': str(line_item),
                                'value': float(value),
                                'created_at': datetime.utcnow()
                            })
                
                if income_data:
                    session.bulk_insert_mappings(IncomeStatement, income_data)
            
            # Save Balance Sheet
            if financials.get('balance_sheet') is not None and not financials['balance_sheet'].empty:
                balance_data = []
                for line_item in financials['balance_sheet'].index:
                    for date_col in financials['balance_sheet'].columns:
                        value = financials['balance_sheet'].loc[line_item, date_col]
                        if pd.notna(value):
                            balance_data.append({
                                'symbol': symbol,
                                'date': date_col,
                                'line_item': str(line_item),
                                'value': float(value),
                                'created_at': datetime.utcnow()
                            })
                
                if balance_data:
                    session.bulk_insert_mappings(BalanceSheet, balance_data)
            
            # Save Cash Flow Statement
            if financials.get('cash_flow') is not None and not financials['cash_flow'].empty:
                cashflow_data = []
                for line_item in financials['cash_flow'].index:
                    for date_col in financials['cash_flow'].columns:
                        value = financials['cash_flow'].loc[line_item, date_col]
                        if pd.notna(value):
                            cashflow_data.append({
                                'symbol': symbol,
                                'date': date_col,
                                'line_item': str(line_item),
                                'value': float(value),
                                'created_at': datetime.utcnow()
                            })
                
                if cashflow_data:
                    session.bulk_insert_mappings(CashFlowStatement, cashflow_data)
            
            session.commit()
            logger.info(f"Saved financial statements for {symbol}")
            return True
        except Exception as e:
            session.rollback()
            logger.error(f"Error saving financial statements: {e}")
            return False
        finally:
            session.close()
    
    def get_financial_statements(self, symbol):
        """Retrieve financial statements from database"""
        session = self.get_session()
        try:
            financials = {
                'income_stmt': None,
                'balance_sheet': None,
                'cash_flow': None
            }
            
            logger.info(f"Retrieving financial statements for {symbol}")
            
            # Get Income Statement
            income_records = session.query(IncomeStatement).filter(IncomeStatement.symbol == symbol).all()
            logger.info(f"Found {len(income_records)} income statement records for {symbol}")
            if income_records:
                income_df = self._build_financial_dataframe(income_records)
                if income_df is not None and not income_df.empty:
                    financials['income_stmt'] = income_df
                    logger.info(f"Built income statement DataFrame with shape {income_df.shape}")
                else:
                    logger.warning(f"Failed to build income statement DataFrame for {symbol}")
            
            # Get Balance Sheet
            balance_records = session.query(BalanceSheet).filter(BalanceSheet.symbol == symbol).all()
            logger.info(f"Found {len(balance_records)} balance sheet records for {symbol}")
            if balance_records:
                balance_df = self._build_financial_dataframe(balance_records)
                if balance_df is not None and not balance_df.empty:
                    financials['balance_sheet'] = balance_df
                    logger.info(f"Built balance sheet DataFrame with shape {balance_df.shape}")
                else:
                    logger.warning(f"Failed to build balance sheet DataFrame for {symbol}")
            
            # Get Cash Flow Statement
            cashflow_records = session.query(CashFlowStatement).filter(CashFlowStatement.symbol == symbol).all()
            logger.info(f"Found {len(cashflow_records)} cash flow records for {symbol}")
            if cashflow_records:
                cashflow_df = self._build_financial_dataframe(cashflow_records)
                if cashflow_df is not None and not cashflow_df.empty:
                    financials['cash_flow'] = cashflow_df
                    logger.info(f"Built cash flow DataFrame with shape {cashflow_df.shape}")
                else:
                    logger.warning(f"Failed to build cash flow DataFrame for {symbol}")
            
            # Return financials if at least one statement was retrieved
            if any(v is not None for v in financials.values()):
                logger.info(f"Successfully retrieved financial statements for {symbol}")
                return financials
            else:
                logger.warning(f"No financial statements found for {symbol}")
                return None
                
        except Exception as e:
            logger.error(f"Error retrieving financial statements for {symbol}: {e}")
            return None
        finally:
            session.close()
    
    def _build_financial_dataframe(self, records):
        """Helper method to build DataFrame from financial records"""
        if not records:
            return None
        
        try:
            data = {}
            for record in records:
                if record.line_item not in data:
                    data[record.line_item] = {}
                data[record.line_item][record.date] = record.value
            
            if not data:
                return None
                
            df = pd.DataFrame(data).T  # Transpose to have line items as rows
            # Sort columns by date descending and ensure proper data types
            df = df.sort_index(axis=1, ascending=False)
            
            # Convert numeric columns to float where possible
            for col in df.columns:
                try:
                    df[col] = pd.to_numeric(df[col], errors='ignore')
                except:
                    pass
                    
            return df
        except Exception as e:
            logger.error(f"Error building financial dataframe: {e}")
            return None
    
    def delete_stock_data(self, symbol):
        """Delete all data for a specific stock symbol"""
        session = self.get_session()
        try:
            session.query(StockData).filter(StockData.symbol == symbol).delete()
            session.query(StockInfo).filter(StockInfo.symbol == symbol).delete()
            session.query(EarningsData).filter(EarningsData.symbol == symbol).delete()
            session.query(IncomeStatement).filter(IncomeStatement.symbol == symbol).delete()
            session.query(BalanceSheet).filter(BalanceSheet.symbol == symbol).delete()
            session.query(CashFlowStatement).filter(CashFlowStatement.symbol == symbol).delete()
            session.commit()
            logger.info(f"Deleted all data for {symbol}")
            return True
        except Exception as e:
            session.rollback()
            logger.error(f"Error deleting stock data: {e}")
            return False
        finally:
            session.close()
    
    def ensure_default_portfolio(self, user_id: str) -> int | None:
        """Return the user's first portfolio bucket id, creating 'My Portfolio' if they have none."""
        session = self.get_session()
        try:
            bucket = (
                session.query(PortfolioBucket)
                .filter(PortfolioBucket.user_id == user_id)
                .order_by(PortfolioBucket.id)
                .first()
            )
            if bucket:
                return bucket.id
            bucket = PortfolioBucket(user_id=user_id, name='My Portfolio')
            session.add(bucket)
            session.commit()
            session.refresh(bucket)
            return bucket.id
        except Exception as e:
            session.rollback()
            logger.error(f"Error ensuring default portfolio: {e}")
            return None
        finally:
            session.close()

    def list_portfolio_buckets(self, user_id: str) -> list[dict]:
        session = self.get_session()
        try:
            buckets = (
                session.query(PortfolioBucket)
                .filter(PortfolioBucket.user_id == user_id)
                .order_by(PortfolioBucket.created_at)
                .all()
            )
            out = []
            for b in buckets:
                count = session.query(Portfolio).filter(Portfolio.portfolio_id == b.id).count()
                out.append(
                    {
                        'id': b.id,
                        'name': b.name,
                        'symbol_count': count,
                        'created_at': b.created_at.isoformat() if b.created_at else None,
                    }
                )
            return out
        except Exception as e:
            logger.error(f"Error listing portfolios: {e}")
            return []
        finally:
            session.close()

    def create_portfolio_bucket(self, user_id: str, name: str) -> dict | None:
        session = self.get_session()
        try:
            clean = name.strip()
            if not clean:
                return None
            existing = (
                session.query(PortfolioBucket)
                .filter(PortfolioBucket.user_id == user_id, PortfolioBucket.name == clean)
                .first()
            )
            if existing:
                return None
            bucket = PortfolioBucket(user_id=user_id, name=clean)
            session.add(bucket)
            session.commit()
            session.refresh(bucket)
            return {'id': bucket.id, 'name': bucket.name, 'symbol_count': 0}
        except Exception as e:
            session.rollback()
            logger.error(f"Error creating portfolio '{name}': {e}")
            return None
        finally:
            session.close()

    def get_portfolio_bucket(self, user_id: str, portfolio_id: int) -> dict | None:
        """The bucket if it exists and belongs to user_id; otherwise None."""
        session = self.get_session()
        try:
            bucket = (
                session.query(PortfolioBucket)
                .filter(PortfolioBucket.id == portfolio_id, PortfolioBucket.user_id == user_id)
                .first()
            )
            if not bucket:
                return None
            count = session.query(Portfolio).filter(Portfolio.portfolio_id == portfolio_id).count()
            return {'id': bucket.id, 'name': bucket.name, 'symbol_count': count}
        except Exception as e:
            logger.error(f"Error fetching portfolio bucket {portfolio_id}: {e}")
            return None
        finally:
            session.close()

    # Holding methods take a portfolio_id the caller has already verified via get_portfolio_bucket(user_id, ...).

    def add_to_portfolio(self, symbol, portfolio_id: int):
        """Add a stock symbol to a portfolio bucket"""
        session = self.get_session()
        try:
            existing = (
                session.query(Portfolio)
                .filter(Portfolio.portfolio_id == portfolio_id, Portfolio.symbol == symbol)
                .first()
            )
            if existing:
                logger.info(f"{symbol} already exists in portfolio {portfolio_id}")
                return True

            portfolio_item = Portfolio(portfolio_id=portfolio_id, symbol=symbol)
            session.add(portfolio_item)
            session.commit()
            logger.info(f"Added {symbol} to portfolio {portfolio_id}")
            return True
        except Exception as e:
            session.rollback()
            logger.error(f"Error adding {symbol} to portfolio: {e}")
            return False
        finally:
            session.close()

    def remove_from_portfolio(self, symbol, portfolio_id: int):
        """Remove a stock symbol from a portfolio bucket"""
        session = self.get_session()
        try:
            deleted = (
                session.query(Portfolio)
                .filter(Portfolio.portfolio_id == portfolio_id, Portfolio.symbol == symbol)
                .delete()
            )
            session.commit()
            if deleted:
                logger.info(f"Removed {symbol} from portfolio {portfolio_id}")
                return True
            return False
        except Exception as e:
            session.rollback()
            logger.error(f"Error removing {symbol} from portfolio: {e}")
            return False
        finally:
            session.close()

    def get_portfolio(self, portfolio_id: int):
        """Retrieve all stock symbols in a portfolio bucket"""
        session = self.get_session()
        try:
            records = (
                session.query(Portfolio)
                .filter(Portfolio.portfolio_id == portfolio_id)
                .order_by(Portfolio.added_at)
                .all()
            )
            symbols = [record.symbol for record in records]
            logger.info(f"Retrieved {len(symbols)} symbols from portfolio {portfolio_id}")
            return symbols
        except Exception as e:
            logger.error(f"Error retrieving portfolio: {e}")
            return []
        finally:
            session.close()

    def get_all_portfolio_symbols(self, user_id: str) -> list[str]:
        """All unique symbols across the user's portfolio buckets."""
        session = self.get_session()
        try:
            rows = (
                session.query(Portfolio.symbol)
                .join(PortfolioBucket, Portfolio.portfolio_id == PortfolioBucket.id)
                .filter(PortfolioBucket.user_id == user_id)
                .distinct()
                .order_by(Portfolio.symbol)
                .all()
            )
            return [r[0] for r in rows]
        except Exception as e:
            logger.error(f"Error retrieving all portfolio symbols: {e}")
            return []
        finally:
            session.close()

    def save_portfolio(self, symbols, portfolio_id: int):
        """Replace holdings in a portfolio bucket"""
        session = self.get_session()
        try:
            session.query(Portfolio).filter(Portfolio.portfolio_id == portfolio_id).delete()
            for symbol in symbols:
                session.add(Portfolio(portfolio_id=portfolio_id, symbol=symbol))
            session.commit()
            logger.info(f"Saved portfolio {portfolio_id} with {len(symbols)} symbols")
            return True
        except Exception as e:
            session.rollback()
            logger.error(f"Error saving portfolio: {e}")
            return False
        finally:
            session.close()

    # --- Options trade journal ---

    @staticmethod
    def _owned_trade_query(session, user_id: str, trade_id: int):
        return session.query(OptionsTrade).filter(OptionsTrade.id == trade_id, OptionsTrade.user_id == user_id)

    def create_options_trade(self, user_id: str, trade_data: dict, legs: list[dict]) -> dict | None:
        session = self.get_session()
        try:
            trade = OptionsTrade(**{**trade_data, 'user_id': user_id})
            session.add(trade)
            session.flush()
            for leg in legs:
                session.add(OptionsLeg(trade_id=trade.id, **leg))
            session.commit()
            session.refresh(trade)
            return self._options_trade_to_dict(trade, session)
        except Exception as e:
            session.rollback()
            logger.error(f"Error creating options trade: {e}")
            return None
        finally:
            session.close()

    def get_options_trade(self, user_id: str, trade_id: int) -> dict | None:
        session = self.get_session()
        try:
            trade = self._owned_trade_query(session, user_id, trade_id).first()
            if not trade:
                return None
            return self._options_trade_to_dict(trade, session)
        except Exception as e:
            logger.error(f"Error fetching options trade {trade_id}: {e}")
            return None
        finally:
            session.close()

    def list_options_trades(self, user_id: str, status: str | None = None, ticker: str | None = None) -> list[dict]:
        session = self.get_session()
        try:
            q = (
                session.query(OptionsTrade)
                .filter(OptionsTrade.user_id == user_id)
                .order_by(OptionsTrade.executed_at.desc())
            )
            if status:
                q = q.filter(OptionsTrade.status == status)
            if ticker:
                q = q.filter(OptionsTrade.ticker == ticker.upper())
            trades = q.all()
            return [self._options_trade_to_dict(t, session) for t in trades]
        except Exception as e:
            logger.error(f"Error listing options trades: {e}")
            return []
        finally:
            session.close()

    def update_options_trade(
        self, user_id: str, trade_id: int, trade_data: dict, legs: list[dict] | None = None
    ) -> dict | None:
        session = self.get_session()
        try:
            trade = self._owned_trade_query(session, user_id, trade_id).first()
            if not trade:
                return None
            if trade.status != 'open':
                return None
            from backend.services.cc_roll_store import guard_trade_update
            guard_trade_update(session, trade, trade_data, legs)
            from backend.services import csp_roll_store
            csp_roll_store.guard_trade_update(session, trade, trade_data, legs)
            for key, val in trade_data.items():
                setattr(trade, key, val)
            trade.updated_at = datetime.utcnow()
            if legs is not None:
                session.query(OptionsLeg).filter(OptionsLeg.trade_id == trade_id).delete()
                for leg in legs:
                    session.add(OptionsLeg(trade_id=trade_id, **leg))
            session.commit()
            session.refresh(trade)
            return self._options_trade_to_dict(trade, session)
        except RollGuardError:
            session.rollback()
            raise
        except Exception as e:
            session.rollback()
            logger.error(f"Error updating options trade {trade_id}: {e}")
            return None
        finally:
            session.close()

    def close_options_trade(self, user_id: str, trade_id: int, close_data: dict) -> dict | None:
        session = self.get_session()
        try:
            trade = self._owned_trade_query(session, user_id, trade_id).first()
            if not trade or trade.status != 'open':
                return None
            for key, val in close_data.items():
                setattr(trade, key, val)
            trade.updated_at = datetime.utcnow()
            session.commit()
            session.refresh(trade)
            return self._options_trade_to_dict(trade, session)
        except Exception as e:
            session.rollback()
            logger.error(f"Error closing options trade {trade_id}: {e}")
            return None
        finally:
            session.close()

    def delete_options_trade(self, user_id: str, trade_id: int) -> bool:
        session = self.get_session()
        try:
            trade = self._owned_trade_query(session, user_id, trade_id).first()
            if not trade:
                return False
            from backend.services.cc_roll_store import guard_trade_delete
            guard_trade_delete(session, trade)
            from backend.services import csp_roll_store
            csp_roll_store.guard_trade_delete(session, trade)
            session.delete(trade)
            session.commit()
            return True
        except RollGuardError:
            session.rollback()
            raise
        except Exception as e:
            session.rollback()
            logger.error(f"Error deleting options trade {trade_id}: {e}")
            return False
        finally:
            session.close()

    @staticmethod
    def _options_trade_to_dict(trade: OptionsTrade, session) -> dict:
        legs = (
            session.query(OptionsLeg)
            .filter(OptionsLeg.trade_id == trade.id)
            .order_by(OptionsLeg.leg_index)
            .all()
        )
        return {
            'id': trade.id,
            'status': trade.status,
            'strategy_type': trade.strategy_type,
            'ticker': trade.ticker,
            'broker': trade.broker,
            'executed_at': trade.executed_at.isoformat() if trade.executed_at else None,
            'expiration_date': trade.expiration_date.date().isoformat() if trade.expiration_date else None,
            'contracts': trade.contracts,
            'net_credit_debit': trade.net_credit_debit,
            'collateral_required': trade.collateral_required,
            'collateral_override': trade.collateral_override,
            'notes': trade.notes,
            'metrics': json.loads(trade.metrics_json) if trade.metrics_json else {},
            'advisory': json.loads(trade.advisory_json) if trade.advisory_json else {},
            'closed_at': trade.closed_at.isoformat() if trade.closed_at else None,
            'close_net_per_contract': trade.close_net_per_contract,
            'realized_pnl': trade.realized_pnl,
            'created_at': trade.created_at.isoformat() if trade.created_at else None,
            'updated_at': trade.updated_at.isoformat() if trade.updated_at else None,
            'legs': [
                {
                    'leg_index': leg.leg_index,
                    'option_type': leg.option_type,
                    'side': leg.side,
                    'strike': leg.strike,
                    'premium_per_contract': leg.premium_per_contract,
                    'expiration_date': leg.expiration_date.date().isoformat() if leg.expiration_date else None,
                }
                for leg in legs
            ],
        }

    def get_ticker_analysis_note(self, user_id: str, ticker: str, note_key: str) -> dict | None:
        session = self.get_session()
        try:
            row = (
                session.query(TickerAnalysisNote)
                .filter(
                    TickerAnalysisNote.user_id == user_id,
                    TickerAnalysisNote.ticker == ticker.upper(),
                    TickerAnalysisNote.note_key == note_key,
                )
                .first()
            )
            if not row:
                return None
            return {
                'ticker': row.ticker,
                'note_key': row.note_key,
                'content': row.content or '',
                'updated_at': row.updated_at.isoformat() if row.updated_at else None,
            }
        except Exception as e:
            logger.error(f"Error fetching ticker note {ticker}/{note_key}: {e}")
            return None
        finally:
            session.close()

    def upsert_ticker_analysis_note(self, user_id: str, ticker: str, note_key: str, content: str) -> dict | None:
        session = self.get_session()
        try:
            ticker = ticker.upper().strip()
            row = (
                session.query(TickerAnalysisNote)
                .filter(
                    TickerAnalysisNote.user_id == user_id,
                    TickerAnalysisNote.ticker == ticker,
                    TickerAnalysisNote.note_key == note_key,
                )
                .first()
            )
            if row:
                row.content = content
                row.updated_at = datetime.utcnow()
            else:
                row = TickerAnalysisNote(user_id=user_id, ticker=ticker, note_key=note_key, content=content)
                session.add(row)
            session.commit()
            session.refresh(row)
            return {
                'ticker': row.ticker,
                'note_key': row.note_key,
                'content': row.content or '',
                'updated_at': row.updated_at.isoformat() if row.updated_at else None,
            }
        except Exception as e:
            session.rollback()
            logger.error(f"Error saving ticker note {ticker}/{note_key}: {e}")
            return None
        finally:
            session.close()

    def _ai_cache_row_to_dict(self, row: AiAnalysisCache) -> dict:
        structured = None
        metrics = None
        if row.structured_json:
            try:
                structured = json.loads(row.structured_json)
            except json.JSONDecodeError:
                structured = None
        if row.metrics_json:
            try:
                metrics = json.loads(row.metrics_json)
            except json.JSONDecodeError:
                metrics = None
        return {
            'ticker': row.ticker,
            'analysis_type': row.analysis_type,
            'model': row.model,
            'markdown': row.markdown or '',
            'structured': structured,
            'metrics': metrics,
            'created_at': row.created_at.isoformat() if row.created_at else None,
            'updated_at': row.updated_at.isoformat() if row.updated_at else None,
        }

    def get_ai_analysis_cache(self, ticker: str, analysis_type: str) -> dict | None:
        session = self.get_session()
        try:
            row = (
                session.query(AiAnalysisCache)
                .filter(
                    AiAnalysisCache.ticker == ticker.upper().strip(),
                    AiAnalysisCache.analysis_type == analysis_type,
                )
                .first()
            )
            if not row:
                return None
            return self._ai_cache_row_to_dict(row)
        except Exception as e:
            logger.error(f"Error fetching AI cache {ticker}/{analysis_type}: {e}")
            return None
        finally:
            session.close()

    def upsert_ai_analysis_cache(
        self,
        ticker: str,
        analysis_type: str,
        markdown: str,
        model: str | None = None,
        structured: dict | list | None = None,
        metrics: dict | list | None = None,
    ) -> dict | None:
        session = self.get_session()
        try:
            ticker = ticker.upper().strip()
            structured_json = json.dumps(structured) if structured is not None else None
            metrics_json = json.dumps(metrics, default=str) if metrics is not None else None
            row = (
                session.query(AiAnalysisCache)
                .filter(
                    AiAnalysisCache.ticker == ticker,
                    AiAnalysisCache.analysis_type == analysis_type,
                )
                .first()
            )
            if row:
                row.markdown = markdown
                row.model = model
                row.structured_json = structured_json
                row.metrics_json = metrics_json
                row.updated_at = datetime.utcnow()
            else:
                row = AiAnalysisCache(
                    ticker=ticker,
                    analysis_type=analysis_type,
                    model=model,
                    markdown=markdown,
                    structured_json=structured_json,
                    metrics_json=metrics_json,
                )
                session.add(row)
            session.commit()
            session.refresh(row)
            return self._ai_cache_row_to_dict(row)
        except Exception as e:
            session.rollback()
            logger.error(f"Error saving AI cache {ticker}/{analysis_type}: {e}")
            return None
        finally:
            session.close()

    _CSP_SCAN_KEEP = 20

    def _csp_scan_to_dict(self, row) -> dict:
        scanned = row.scanned_at.isoformat() + 'Z' if row.scanned_at else None
        return {
            'ticker': row.ticker,
            'scanned_at': scanned,
            'spot': row.spot,
            'match_count': row.match_count,
            'filters': json.loads(row.filters_json or '{}'),
            'contracts': json.loads(row.results_json or '[]'),
        }

    def list_csp_scans(self, user_id: str) -> list[dict]:
        session = self.get_session()
        try:
            rows = (
                session.query(CspScan)
                .filter(CspScan.user_id == user_id)
                .order_by(CspScan.scanned_at.desc(), CspScan.id.desc())
                .limit(self._CSP_SCAN_KEEP)
                .all()
            )
            return [self._csp_scan_to_dict(row) for row in rows]
        except Exception as e:
            logger.error(f"Error listing CSP scans: {e}")
            return []
        finally:
            session.close()

    def upsert_csp_scan(self, user_id: str, result: dict) -> dict | None:
        session = self.get_session()
        try:
            ticker = str(result.get('ticker') or '').upper().strip()
            if not ticker:
                return None
            scanned_raw = str(result.get('scanned_at') or '').replace('Z', '+00:00')
            scanned_at = datetime.fromisoformat(scanned_raw).replace(tzinfo=None) if scanned_raw else datetime.utcnow()
            row = (
                session.query(CspScan)
                .filter(CspScan.user_id == user_id, CspScan.ticker == ticker)
                .first()
            )
            payload = dict(
                scanned_at=scanned_at,
                spot=result.get('spot'),
                filters_json=json.dumps(result.get('filters') or {}),
                results_json=json.dumps(result.get('contracts') or []),
                match_count=len(result.get('contracts') or []),
            )
            if row:
                for key, value in payload.items():
                    setattr(row, key, value)
            else:
                row = CspScan(user_id=user_id, ticker=ticker, **payload)
                session.add(row)
            session.flush()
            extras = (
                session.query(CspScan)
                .filter(CspScan.user_id == user_id)
                .order_by(CspScan.scanned_at.desc(), CspScan.id.desc())
                .offset(self._CSP_SCAN_KEEP)
                .all()
            )
            for extra in extras:
                session.delete(extra)
            session.commit()
            session.refresh(row)
            return self._csp_scan_to_dict(row)
        except Exception as e:
            session.rollback()
            logger.error(f"Error saving CSP scan: {e}")
            return None
        finally:
            session.close()

    _CC_SCAN_KEEP = 20

    def _cc_scan_to_dict(self, row) -> dict:
        scanned = row.scanned_at.isoformat() + 'Z' if row.scanned_at else None
        return {
            'ticker': row.ticker,
            'scanned_at': scanned,
            'spot': row.spot,
            'mode': row.mode or 'classic',
            'earnings_date': row.earnings_date,
            'match_count': row.match_count,
            'filters': json.loads(row.filters_json or '{}'),
            'contracts': json.loads(row.results_json or '[]'),
        }

    def list_cc_scans(self, user_id: str) -> list[dict]:
        session = self.get_session()
        try:
            rows = (
                session.query(CcScan)
                .filter(CcScan.user_id == user_id)
                .order_by(CcScan.scanned_at.desc(), CcScan.id.desc())
                .limit(self._CC_SCAN_KEEP)
                .all()
            )
            return [self._cc_scan_to_dict(row) for row in rows]
        except Exception as e:
            logger.error(f"Error listing covered-call scans: {e}")
            return []
        finally:
            session.close()

    def upsert_cc_scan(self, user_id: str, result: dict) -> dict | None:
        session = self.get_session()
        try:
            ticker = str(result.get('ticker') or '').upper().strip()
            if not ticker:
                return None
            scanned_raw = str(result.get('scanned_at') or '').replace('Z', '+00:00')
            scanned_at = datetime.fromisoformat(scanned_raw).replace(tzinfo=None) if scanned_raw else datetime.utcnow()
            row = (
                session.query(CcScan)
                .filter(CcScan.user_id == user_id, CcScan.ticker == ticker)
                .first()
            )
            payload = dict(
                mode=result.get('mode') or 'classic',
                earnings_date=result.get('earnings_date'),
                scanned_at=scanned_at,
                spot=result.get('spot'),
                filters_json=json.dumps(result.get('filters') or {}),
                results_json=json.dumps(result.get('contracts') or []),
                match_count=len(result.get('contracts') or []),
            )
            if row:
                for key, value in payload.items():
                    setattr(row, key, value)
            else:
                row = CcScan(user_id=user_id, ticker=ticker, **payload)
                session.add(row)
            session.flush()
            extras = (
                session.query(CcScan)
                .filter(CcScan.user_id == user_id)
                .order_by(CcScan.scanned_at.desc(), CcScan.id.desc())
                .offset(self._CC_SCAN_KEEP)
                .all()
            )
            for extra in extras:
                session.delete(extra)
            session.commit()
            session.refresh(row)
            return self._cc_scan_to_dict(row)
        except Exception as e:
            session.rollback()
            logger.error(f"Error saving covered-call scan: {e}")
            return None
        finally:
            session.close()

    def _csp_profile_to_dict(self, row) -> dict:
        return {
            'id': row.id,
            'name': row.name,
            'filters': json.loads(row.filters_json or '{}'),
        }

    def _seed_csp_profiles(self, session, user_id: str) -> None:
        from backend.services.csp_scan_service import PRESET_PROFILES, filters_to_dict

        for name, filters in PRESET_PROFILES:
            session.add(CspRiskProfile(
                user_id=user_id,
                name=name,
                filters_json=json.dumps(filters_to_dict(filters)),
            ))

    def list_csp_profiles(self, user_id: str) -> list[dict]:
        session = self.get_session()
        try:
            rows = (
                session.query(CspRiskProfile)
                .filter(CspRiskProfile.user_id == user_id)
                .order_by(CspRiskProfile.id.asc())
                .all()
            )
            if not rows:
                self._seed_csp_profiles(session, user_id)
                session.commit()
                rows = (
                    session.query(CspRiskProfile)
                    .filter(CspRiskProfile.user_id == user_id)
                    .order_by(CspRiskProfile.id.asc())
                    .all()
                )
            return [self._csp_profile_to_dict(row) for row in rows]
        except Exception as e:
            session.rollback()
            logger.error(f"Error listing CSP profiles: {e}")
            return []
        finally:
            session.close()

    def create_csp_profile(self, user_id: str, name: str, filters: dict) -> tuple[dict | None, str | None]:
        from sqlalchemy.exc import IntegrityError

        session = self.get_session()
        try:
            row = CspRiskProfile(user_id=user_id, name=name, filters_json=json.dumps(filters))
            session.add(row)
            session.commit()
            session.refresh(row)
            return self._csp_profile_to_dict(row), None
        except IntegrityError:
            session.rollback()
            return None, "duplicate"
        except Exception as e:
            session.rollback()
            logger.error(f"Error creating CSP profile: {e}")
            return None, "error"
        finally:
            session.close()

    def update_csp_profile(
        self,
        user_id: str,
        profile_id: int,
        *,
        name: str | None = None,
        filters: dict | None = None,
    ) -> tuple[dict | None, str | None]:
        from sqlalchemy.exc import IntegrityError

        session = self.get_session()
        try:
            row = (
                session.query(CspRiskProfile)
                .filter(CspRiskProfile.user_id == user_id, CspRiskProfile.id == profile_id)
                .first()
            )
            if not row:
                return None, "missing"
            if name is not None:
                row.name = name
            if filters is not None:
                row.filters_json = json.dumps(filters)
            session.commit()
            session.refresh(row)
            return self._csp_profile_to_dict(row), None
        except IntegrityError:
            session.rollback()
            return None, "duplicate"
        except Exception as e:
            session.rollback()
            logger.error(f"Error updating CSP profile: {e}")
            return None, "error"
        finally:
            session.close()

    def delete_csp_profile(self, user_id: str, profile_id: int) -> bool:
        session = self.get_session()
        try:
            row = (
                session.query(CspRiskProfile)
                .filter(CspRiskProfile.user_id == user_id, CspRiskProfile.id == profile_id)
                .first()
            )
            if not row:
                return False
            session.delete(row)
            session.commit()
            return True
        except Exception as e:
            session.rollback()
            logger.error(f"Error deleting CSP profile: {e}")
            return False
        finally:
            session.close()

    def _cc_profile_to_dict(self, row) -> dict:
        return {
            'id': row.id,
            'name': row.name,
            'filters': json.loads(row.filters_json or '{}'),
        }

    def _seed_cc_profiles(self, session, user_id: str) -> None:
        from backend.services.cc_scan_service import PRESET_PROFILES, filters_to_dict

        for name, filters in PRESET_PROFILES:
            session.add(CcRiskProfile(
                user_id=user_id,
                name=name,
                filters_json=json.dumps(filters_to_dict(filters)),
            ))

    def list_cc_profiles(self, user_id: str) -> list[dict]:
        session = self.get_session()
        try:
            rows = (
                session.query(CcRiskProfile)
                .filter(CcRiskProfile.user_id == user_id)
                .order_by(CcRiskProfile.id.asc())
                .all()
            )
            if not rows:
                self._seed_cc_profiles(session, user_id)
                session.commit()
                rows = (
                    session.query(CcRiskProfile)
                    .filter(CcRiskProfile.user_id == user_id)
                    .order_by(CcRiskProfile.id.asc())
                    .all()
                )
            return [self._cc_profile_to_dict(row) for row in rows]
        except Exception as e:
            session.rollback()
            logger.error(f"Error listing covered-call profiles: {e}")
            return []
        finally:
            session.close()

    def create_cc_profile(self, user_id: str, name: str, filters: dict) -> tuple[dict | None, str | None]:
        from sqlalchemy.exc import IntegrityError

        session = self.get_session()
        try:
            row = CcRiskProfile(user_id=user_id, name=name, filters_json=json.dumps(filters))
            session.add(row)
            session.commit()
            session.refresh(row)
            return self._cc_profile_to_dict(row), None
        except IntegrityError:
            session.rollback()
            return None, "duplicate"
        except Exception as e:
            session.rollback()
            logger.error(f"Error creating covered-call profile: {e}")
            return None, "error"
        finally:
            session.close()

    def update_cc_profile(
        self,
        user_id: str,
        profile_id: int,
        *,
        name: str | None = None,
        filters: dict | None = None,
    ) -> tuple[dict | None, str | None]:
        from sqlalchemy.exc import IntegrityError

        session = self.get_session()
        try:
            row = (
                session.query(CcRiskProfile)
                .filter(CcRiskProfile.user_id == user_id, CcRiskProfile.id == profile_id)
                .first()
            )
            if not row:
                return None, "missing"
            if name is not None:
                row.name = name
            if filters is not None:
                row.filters_json = json.dumps(filters)
            session.commit()
            session.refresh(row)
            return self._cc_profile_to_dict(row), None
        except IntegrityError:
            session.rollback()
            return None, "duplicate"
        except Exception as e:
            session.rollback()
            logger.error(f"Error updating covered-call profile: {e}")
            return None, "error"
        finally:
            session.close()

    def delete_cc_profile(self, user_id: str, profile_id: int) -> bool:
        session = self.get_session()
        try:
            row = (
                session.query(CcRiskProfile)
                .filter(CcRiskProfile.user_id == user_id, CcRiskProfile.id == profile_id)
                .first()
            )
            if not row:
                return False
            session.delete(row)
            session.commit()
            return True
        except Exception as e:
            session.rollback()
            logger.error(f"Error deleting covered-call profile: {e}")
            return False
        finally:
            session.close()

