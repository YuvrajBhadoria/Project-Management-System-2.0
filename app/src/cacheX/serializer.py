import json 
from turtle import st
from uuid import UUID
from datetime import datetime,date
from decimal import Decimal

def default_encoder(value):
    
    if isinstance(value , UUID):
        return str(value)
    
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    
    if isinstance(value, Decimal):
        return str(value)

    raise TypeError(f"Unsupported type {type(value)}")

def serialize(value):
    return json.dumps(
        value,
        default=default_encoder,
        separators=(",", ":")
    )

def deserialize(value):
    return json.loads(value)