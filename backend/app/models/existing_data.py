from sqlalchemy import (
    Column, Integer, String, Boolean, DateTime, ForeignKey, Computed, Text
)
from sqlalchemy.orm import relationship
from app.db.session import Base
from app.models.base import TimestampMixin

# ==========================================
# 1. CORE ENTITIES (The "Nouns")
# ==========================================

class Address(Base, TimestampMixin):
    __tablename__ = "Address"
    Id = Column(Integer, primary_key=True, autoincrement=True)
    Address1 = Column(String(500), nullable=False)
    Address2 = Column(String(500), nullable=True)
    City = Column(String(150), nullable=True)
    State = Column(String(5), nullable=True)
    Zip = Column(String(15), nullable=True)
    County = Column(String(150), nullable=True)
    Zip4 = Column(String(15), nullable=True)
    MSA = Column(String(150), nullable=True)
    CBSA = Column(String(150), nullable=True)
    CSA = Column(String(150), Computed("[MSA]"))
    CBSA_MSA = Column(String(150), Computed("[CBSA]"))

class Brand(Base):
    __tablename__ = "Brand"
    Id = Column(Integer, primary_key=True, autoincrement=True)
    BrandName = Column(String(255), nullable=False)
    FRUNS = Column(Integer, nullable=False, unique=True)

class Franchisee(Base, TimestampMixin):
    __tablename__ = "Franchisee"
    Id = Column(Integer, primary_key=True, autoincrement=True)
    FranchiseeNum = Column(Integer, nullable=True)
    Name = Column(String(255), nullable=False)
    UnitCompanyName = Column(String(255), nullable=True)
    Phone1 = Column(String(50), nullable=True)
    Phone2 = Column(String(50), nullable=True)
    Website = Column(String(255), nullable=True)
    Email = Column(String(255), nullable=True)
    LastVerified = Column(DateTime, nullable=True)
    FranchiseeNumHistorical = Column(Integer, nullable=True)
    Description = Column(Text, nullable=True)
    LinkedIn = Column(String(255), nullable=True)
    Facebook = Column(String(255), nullable=True)
    GeneralNotes = Column(Text, nullable=True)
    CompanyNotes = Column(Text, nullable=True)
    F_Units = Column(Integer, nullable=True)
    CalculatedUnits = Column(Integer, nullable=True, default=None)
    VerifiedUnits = Column(Integer, nullable=True)
    Ext1 = Column(String(50), nullable=True)
    StatusID = Column(Integer, ForeignKey('FranchiseeStatus.Id'), nullable=False, default=1)
    MergedWith = Column(Integer, nullable=True)
    
    status = relationship("FranchiseeStatus")

class Contact(Base, TimestampMixin):
    __tablename__ = "Contact"
    Id = Column(Integer, primary_key=True, autoincrement=True)
    Name = Column(String(255), nullable=False)
    Phone1 = Column(String(255), nullable=True)
    Phone2 = Column(String(255), nullable=True)
    Email = Column(String(150), nullable=True)
    HomeAddressID = Column(Integer, ForeignKey('Address.Id'), nullable=True)
    LinkedIn = Column(String(255), nullable=True)
    Facebook = Column(String(255), nullable=True)
    Title = Column(String(255), nullable=True)
    Ext1 = Column(String(50), nullable=True)
    Email2 = Column(String(150), nullable=True)
    PrimaryTitleCodeID = Column(Integer, ForeignKey('TitleCode.ID'), nullable=True)
    SecondaryTitleCodeID = Column(Integer, ForeignKey('TitleCode.ID'), nullable=True)
    
    home_address = relationship("Address")
    primary_title = relationship("TitleCode", foreign_keys=[PrimaryTitleCodeID])
    secondary_title = relationship("TitleCode", foreign_keys=[SecondaryTitleCodeID])

class Unit(Base, TimestampMixin):
    __tablename__ = "Unit"
    Id = Column(Integer, primary_key=True, autoincrement=True)
    UnitNumber = Column(String(25), nullable=True)
    FRUNS = Column(Integer, ForeignKey('Brand.FRUNS'), nullable=True)
    AddressID = Column(Integer, ForeignKey('Address.Id'), nullable=True)
    Program = Column(String(50), nullable=True)
    StartedDate = Column(DateTime, nullable=True)
    AgreementDate = Column(DateTime, nullable=True)
    Email = Column(String(255), nullable=True)
    Phone1 = Column(String(50), nullable=True)
    Ext1 = Column(String(50), nullable=True)
    Phone2 = Column(String(50), nullable=True)
    UnitCompanyName = Column(String(255), nullable=True)
    POS = Column(String(255), nullable=True)
    SourceId = Column(String(255), nullable=True)
    SourceDate = Column(DateTime, nullable=True)
    
    brand = relationship("Brand")
    address = relationship("Address")


# ==========================================
# 2. GLUE / JUNCTION TABLES (The Relationships)
# ==========================================

class FranchiseeBrand(Base):
    __tablename__ = "FranchiseeBrand"
    Id = Column(Integer, primary_key=True, autoincrement=True)
    FranchiseeID = Column(Integer, ForeignKey('Franchisee.Id'), nullable=False)
    FRUNS = Column(Integer, ForeignKey('Brand.FRUNS'), nullable=False)
    
    franchisee = relationship("Franchisee")
    brand = relationship("Brand")

class FranchiseeOffice(Base):
    __tablename__ = "FranchiseeOffice"
    Id = Column(Integer, primary_key=True, autoincrement=True)
    FranchiseeID = Column(Integer, ForeignKey('Franchisee.Id'), nullable=False)
    AddressID = Column(Integer, ForeignKey('Address.Id'), nullable=False)
    IsHQ = Column(Boolean, nullable=False)
    
    franchisee = relationship("Franchisee")
    address = relationship("Address")

class ContactBrand(Base):
    __tablename__ = "ContactBrand"
    Id = Column(Integer, primary_key=True, autoincrement=True)
    ContactID = Column(Integer, ForeignKey('Contact.Id'), nullable=False)
    FRUNS = Column(Integer, ForeignKey('Brand.FRUNS'), nullable=False)
    RelationshipID = Column(Integer, ForeignKey('Relationship.Id'), nullable=False)
    
    contact = relationship("Contact")
    brand = relationship("Brand")
    relationship_obj = relationship("Relationship")

class FranchiseeContact(Base):
    __tablename__ = "FranchiseeContact"
    FranchiseeID = Column(Integer, ForeignKey('Franchisee.Id'), primary_key=True, nullable=False)
    ContactID = Column(Integer, ForeignKey('Contact.Id'), primary_key=True, nullable=False)
    
    franchisee = relationship("Franchisee")
    contact = relationship("Contact")

class FranchiseeUnit(Base):
    __tablename__ = "FranchiseeUnit"
    FranchiseeID = Column(Integer, ForeignKey('Franchisee.Id'), primary_key=True, nullable=False)
    UnitID = Column(Integer, ForeignKey('Unit.Id'), primary_key=True, nullable=False)
    
    franchisee = relationship("Franchisee")
    unit = relationship("Unit")


# ==========================================
# 3. REFERENCE TABLES (Read-Only for your tool)
# ==========================================

class FranchiseeStatus(Base):
    __tablename__ = "FranchiseeStatus"
    Id = Column(Integer, primary_key=True, autoincrement=True)
    Name = Column(String(50), nullable=False)
    Description = Column(String(50), nullable=True)

class Relationship(Base):
    __tablename__ = "Relationship"
    Id = Column(Integer, primary_key=True, autoincrement=True)
    Name = Column(String(255), nullable=False)
    Code = Column(String(2), nullable=False)

class TitleCode(Base):
    __tablename__ = "TitleCode"
    ID = Column(Integer, primary_key=True, autoincrement=True)
    Title = Column(String(100), nullable=False)

# class State(Base):
#     __tablename__ = "State"
#     Id = Column(Integer, primary_key=True, autoincrement=True)
#     Name = Column(String(100), nullable=False)
#     Abrv = Column(String(10), nullable=False)

# class ZIPCode(Base):
#     __tablename__ = "ZIPCode"
#     id = Column(Integer, primary_key=True, autoincrement=True) 
#     MZip = Column(String(255), nullable=True)
#     MCounty = Column(String(255), nullable=True)
#     MCounty_FIPS_ID = Column(String(255), nullable=True)

# class CBSA(Base):
#     __tablename__ = "CBSA"
#     id = Column(Integer, primary_key=True, autoincrement=True) 
#     CZip = Column(String(15), nullable=True)
#     CBSA_MSA = Column("CBSA-MSA", String(255), nullable=True)
#     CSA = Column(String(255), nullable=True)

# class BrandIndustry(Base):
#     __tablename__ = "BrandIndustry"
#     Id = Column(Integer, primary_key=True, autoincrement=True)
#     FRUNS = Column(Integer, ForeignKey('Brand.FRUNS'), nullable=False)
#     Industry = Column(String(255), nullable=False)
#     IndustryType = Column(String(50), nullable=True, default='NON-FOOD')
    
#     brand = relationship("Brand")

# class BrandSector(Base):
#     __tablename__ = "BrandSector"
#     Id = Column(Integer, primary_key=True, autoincrement=True)
#     FRUNS = Column(Integer, ForeignKey('Brand.FRUNS'), nullable=False)
#     Sector = Column(String(255), nullable=False)
    
#     brand = relationship("Brand")