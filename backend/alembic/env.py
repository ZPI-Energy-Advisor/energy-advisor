from logging.config import fileConfig

from sqlalchemy import pool
from sqlalchemy import create_engine

from alembic import context
import sys
import os

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from app.database import database_url, Base

# Importy rejestrują modele w Base.metadata (potrzebne do autogenerate).
from app.models.User import User  # noqa: F401
from app.models.Token import Token  # noqa: F401
from app.models.PrivacyConsent import PrivacyConsent  # noqa: F401
from app.models.EnergyDataFile import EnergyDataFile  # noqa: F401
from app.models.Simulation import Simulation  # noqa: F401
from app.models.RcePriceObservation import RcePriceObservation  # noqa: F401
from app.models.RcEmPriceObservation import RcEmPriceObservation  # noqa: F401
from app.models.PriceSyncRun import PriceSyncRun  # noqa: F401
from app.models.UserProfile import UserProfile  # noqa: F401
from app.models.EnergyReading import EnergyReading  # noqa: F401
from app.models.NewModels import (
    RegulatoryPeriod,  # noqa: F401
    CapacityFeeThreshold,  # noqa: F401
    TransitionFeeThreshold,  # noqa: F401
    TariffDefinition,  # noqa: F401
    OsdVariableNetworkRate,  # noqa: F401
    OsdSubscriptionFee,  # noqa: F401
    SupplierUreRate,  # noqa: F401
    TariffZoneHour,  # noqa: F401
    UnsupportedTariff,  # noqa: F401
)
from app.models.DeviceCategory import DeviceCategory  # noqa: F401
from app.models.DeviceType import DeviceType  # noqa: F401
from app.models.DeviceInstance import DeviceInstance  # noqa: F401
from app.models.DeviceInstanceFile import DeviceInstanceFile  # noqa: F401
from app.models.DeviceProgram import DeviceProgram  # noqa: F401
from app.models.DeviceAction import DeviceAction  # noqa: F401
from app.models.DeviceSlotUsage import DeviceSlotUsage  # noqa: F401
from app.models.HomeConnection import HomeConnection  # noqa: F401
from app.models.HomeEvent import HomeEvent  # noqa: F401
from app.models.PlanningTemplate import PlanningTemplate  # noqa: F401
from app.models.DayPlan import DayPlan  # noqa: F401
from app.models.PlanRun import PlanRun  # noqa: F401
from app.models.PeriodPlanJob import PeriodPlanJob  # noqa: F401
from app.models.WeatherObservation import WeatherObservation  # noqa: F401


os.environ["PGCLIENTENCODING"] = "utf-8"


# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config

# Interpret the config file for Python logging.
# This line sets up loggers basically.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# add your model's MetaData object here
# for 'autogenerate' support
# from myapp import mymodel
# target_metadata = mymodel.Base.metadata
target_metadata = Base.metadata

# other values from the config, defined by the needs of env.py,
# can be acquired:
# my_important_option = config.get_main_option("my_important_option")
# ... etc.


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode.

    This configures the context with just a URL
    and not an Engine, though an Engine is acceptable
    here as well.  By skipping the Engine creation
    we don't even need a DBAPI to be available.

    Calls to context.execute() here emit the given string to the
    script output.

    """
    url = database_url
    #url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


# def run_migrations_online() -> None:
#     """Run migrations in 'online' mode.

#     In this scenario we need to create an Engine
#     and associate a connection with the context.

#     """
#     url = database_url
#     connectable = engine_from_config(
#         config.get_section(config.config_ini_section, {}),
#         prefix="sqlalchemy.",
#         poolclass=pool.NullPool,
#         url=url,
#     )

#     with connectable.connect() as connection:
#         context.configure(
#             connection=connection, target_metadata=target_metadata
#         )

#         with context.begin_transaction():
#             context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""
    url = database_url
    
    connectable = create_engine(
        url, 
        poolclass=pool.NullPool,
        connect_args={"client_encoding": "utf8"}
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection, 
            target_metadata=target_metadata
        )

        with context.begin_transaction():
            context.run_migrations()
            
if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
