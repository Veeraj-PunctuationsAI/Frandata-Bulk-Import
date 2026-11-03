export type ColConfig = { field: string; header: string; minWidth?: number; width?: number; isLink?: boolean };

const UNIT_ADDRESS_COLS: ColConfig[] = [
  { field: "FranchiseeId",      header: "FID",             minWidth: 60,  isLink: true },
  { field: "FranchiseeCompany", header: "Franchisee",      minWidth: 150 },
  { field: "UnitCompanyName",  header: "Unit Company",    minWidth: 150 },
  { field: "ContactName",       header: "Contact Name",    minWidth: 130 },
  { field: "Address1",           header: "Address 1",       minWidth: 160 },
  { field: "Address2",           header: "Address 2",       minWidth: 140 },
  { field: "City",               header: "City",            minWidth: 100 },
  { field: "State",              header: "State",           minWidth: 70  },
  { field: "Zip",                header: "ZIP",             minWidth: 80  },
  { field: "ContactPhone",      header: "Contact Phone",   minWidth: 130 },
  { field: "ContactPhone2",     header: "Contact Phone 2", minWidth: 140 },
  { field: "ContactEmail1",     header: "Contact Email",   minWidth: 170 },
  { field: "ContactEmail2",     header: "Contact Email 2", minWidth: 170 },
  { field: "UnitPhone",         header: "Unit Phone",      minWidth: 120 },
  { field: "UnitStoreId",       header: "Store ID",        minWidth: 100 },
  { field: "UnitEmail",          header: "Unit Email",      minWidth: 160 },
  { field: "UnitId",            header: "Unit ID",         minWidth: 80  },
// HQ address fields (secondary)
  { field: "HQAddress1",        header: "HQ Address 1",    minWidth: 160 },
  { field: "HQAddress2",        header: "HQ Address 2",    minWidth: 140 },
  { field: "HQCity",             header: "HQ City",         minWidth: 100 },
  { field: "HQState",            header: "HQ State",        minWidth: 70  },
  { field: "HQZip",              header: "HQ ZIP",          minWidth: 80  },
  { field: "HQPhone1",           header: "HQ Phone",        minWidth: 120 },
  { field: "HQEmail",            header: "HQ Email",        minWidth: 160 },
  { field: "HQWebsite",          header: "HQ Website",      minWidth: 160 },
];


const HQ_ADDRESS_COLS: ColConfig[] = [
  { field: "FranchiseeId",      header: "FID",             minWidth: 60,  isLink: true },
  { field: "FranchiseeCompany", header: "Franchisee",      minWidth: 150 },
  { field: "UnitCompanyName",  header: "Unit Company",    minWidth: 150 },
  { field: "ContactName",       header: "Contact Name",    minWidth: 130 },
  // HQ address fields
  { field: "HQAddress1",        header: "HQ Address 1",    minWidth: 160 },
  { field: "HQAddress2",        header: "HQ Address 2",    minWidth: 140 },
  { field: "HQCity",             header: "HQ City",         minWidth: 100 },
  { field: "HQState",            header: "HQ State",        minWidth: 70  },
  { field: "HQZip",              header: "HQ ZIP",          minWidth: 80  },
  { field: "HQPhone1",           header: "HQ Phone",        minWidth: 120 },
  { field: "HQEmail",            header: "HQ Email",        minWidth: 160 },
  { field: "HQWebsite",          header: "HQ Website",      minWidth: 160 },
  // Unit address (secondary)
  { field: "Address1",           header: "Unit Address",    minWidth: 160 },
  { field: "City",               header: "City",            minWidth: 100 },
  { field: "State",              header: "State",           minWidth: 70  },
  { field: "Zip",                header: "ZIP",             minWidth: 80  },
  { field: "UnitId",            header: "Unit ID",         minWidth: 80  },
];


const BRAND_COLS: ColConfig[] = [
  { field: "BrandName", header: "Brand Name", minWidth: 140 },
  { field: "Fruns",     header: "Fruns",      minWidth: 80  },
];

// partial-update: per-subtype column sets
const PARTIAL_PHONE_COLS: ColConfig[] = [
  { field: "FranchiseeId",   header: "FID",        minWidth: 60,  isLink: true },
  { field: "UnitId",         header: "Unit ID",    minWidth: 80  },
  { field: "BrandName",       header: "Brand Name", minWidth: 140 },
  { field: "UnitPhone",      header: "Phone 1",   minWidth: 120 },
  { field: "UnitPhone2",     header: "Phone 2",   minWidth: 120 },
  { field: "UnitPhoneExt",  header: "Ext",       minWidth: 70  },
  { field: "Address1",        header: "Address",   minWidth: 160 },
  { field: "City",            header: "City",      minWidth: 100 },
  { field: "State",           header: "State",     minWidth: 70  },
  { field: "Zip",             header: "ZIP",       minWidth: 80  },
];

const PARTIAL_UNITS_FOR_FRANCHISEE_COLS: ColConfig[] = [
  { field: "FranchiseeId",      header: "FID",         minWidth: 60,  isLink: true },
  { field: "FranchiseeCompany", header: "Franchisee",  minWidth: 150 },
  { field: "UnitCompanyName",  header: "Company",     minWidth: 140 },
  { field: "Address1",           header: "Address",     minWidth: 160 },
  { field: "Address2",           header: "Address 2",   minWidth: 140 },
  { field: "City",               header: "City",        minWidth: 100 },
  { field: "State",              header: "State",       minWidth: 70  },
  { field: "Zip",                header: "ZIP",         minWidth: 80  },
  { field: "UnitPhone",         header: "Phone 1",     minWidth: 120 },
  { field: "UnitPhone2",        header: "Phone 2",     minWidth: 120 },
];

const PARTIAL_CONTACT_SOCIAL_COLS: ColConfig[] = [
  { field: "ContactId",         header: "Contact ID",   minWidth: 100 },
  { field: "ContactName",       header: "Contact Name", minWidth: 130 },
  { field: "ContactTitle",      header: "Title",        minWidth: 100 },
  { field: "ContactPhone1",     header: "Phone 1",      minWidth: 120 },
  { field: "ContactPhone2",     header: "Phone 2",      minWidth: 120 },
  { field: "ContactPhoneExt",  header: "Ext",          minWidth: 70  },
  { field: "ContactEmail1",     header: "Email 1",      minWidth: 160 },
  { field: "ContactEmail2",     header: "Email 2",      minWidth: 160 },
  { field: "ContactLinkedIn",   header: "LinkedIn",     minWidth: 130 },
  { field: "ContactFacebook",   header: "Facebook",     minWidth: 120 },
  { field: "FranchiseeId",      header: "FID",          minWidth: 60,  isLink: true },
  { field: "FranchiseeCompany", header: "Franchisee",   minWidth: 150 },
  { field: "UnitCompanyName",   header: "Unit Company", minWidth: 140 },
];

const PARTIAL_CONTACT_BY_ID_COLS: ColConfig[] = [
  { field: "ContactId",         header: "Contact ID",   minWidth: 100 },
  { field: "ContactName",       header: "Contact Name", minWidth: 130 },
  { field: "ContactTitle",      header: "Title",        minWidth: 100 },
  { field: "ContactPhone1",     header: "Phone 1",      minWidth: 120 },
  { field: "ContactPhone2",     header: "Phone 2",      minWidth: 120 },
  { field: "ContactPhoneExt",  header: "Ext",          minWidth: 70  },
  { field: "ContactEmail1",     header: "Email 1",      minWidth: 160 },
  { field: "ContactEmail2",     header: "Email 2",      minWidth: 160 },
  { field: "ContactLinkedIn",   header: "LinkedIn",     minWidth: 130 },
  { field: "ContactFacebook",   header: "Facebook",     minWidth: 120 },
  { field: "FranchiseeId",      header: "FID",          minWidth: 60,  isLink: true },
  { field: "FranchiseeCompany", header: "Franchisee",   minWidth: 150 },
];


const PARTIAL_CONTACTS_FOR_FRANCHISEE_COLS: ColConfig[] = [
  { field: "ContactId",         header: "Contact ID",   minWidth: 100 },
  { field: "FranchiseeId",      header: "FID",          minWidth: 60,  isLink: true },
  { field: "FranchiseeCompany", header: "Franchisee",   minWidth: 150 },
  { field: "ContactName",       header: "Contact Name", minWidth: 130 },
  { field: "ContactTitle",      header: "Title",        minWidth: 100 },
  { field: "ContactPhone1",     header: "Phone 1",      minWidth: 120 },
  { field: "ContactPhone2",     header: "Phone 2",      minWidth: 120 },
  { field: "ContactPhoneExt",  header: "Ext",          minWidth: 70  },
  { field: "ContactEmail1",     header: "Email 1",      minWidth: 160 },
  { field: "ContactEmail2",     header: "Email 2",      minWidth: 160 },
  { field: "ContactLinkedIn",   header: "LinkedIn",     minWidth: 130 },
  { field: "ContactFacebook",   header: "Facebook",     minWidth: 120 },
];

const PARTIAL_CONTACTS_BY_COMPANY_COLS: ColConfig[] = [
  { field: "ContactId",         header: "Contact ID",   minWidth: 100 },
  { field: "CompanyName",       header: "Company",      minWidth: 140 },
  { field: "FranchiseeCompany", header: "Franchisee",   minWidth: 150 },
  { field: "FranchiseeId",      header: "FID",          minWidth: 60,  isLink: true },
  { field: "ContactName",       header: "Contact Name", minWidth: 130 },
  { field: "ContactTitle",      header: "Title",        minWidth: 100 },
  { field: "ContactPhone1",     header: "Phone 1",      minWidth: 120 },
  { field: "ContactPhone2",     header: "Phone 2",      minWidth: 120 },
  { field: "ContactPhoneExt",  header: "Ext",          minWidth: 70  },
  { field: "ContactEmail1",     header: "Email 1",      minWidth: 160 },
  { field: "ContactEmail2",     header: "Email 2",      minWidth: 160 },
  { field: "ContactLinkedIn",   header: "LinkedIn",     minWidth: 130 },
  { field: "ContactFacebook",   header: "Facebook",     minWidth: 120 },
];

// Fallback used when subType is not provided (shows all possible partial-update fields)
const PARTIAL_UPDATE_COLS: ColConfig[] = [
  { field: "ContactId",              header: "Contact ID",      minWidth: 100 },
  { field: "ContactName",            header: "Contact Name",    minWidth: 130 },
  { field: "ContactTitle",           header: "Title",           minWidth: 100 },
  { field: "ContactPhone1",          header: "Contact Phone 1", minWidth: 140 },
  { field: "ContactPhone2",          header: "Contact Phone 2", minWidth: 140 },
  { field: "ContactPhoneExt",        header: "Ext",             minWidth: 70  },
  { field: "ContactEmail1",          header: "Email 1",         minWidth: 160 },
  { field: "ContactEmail2",          header: "Email 2",         minWidth: 160 },
  { field: "ContactLinkedIn",        header: "LinkedIn",        minWidth: 130 },
  { field: "ContactFacebook",        header: "Facebook",        minWidth: 120 },
  { field: "FranchiseeId",           header: "FID",             minWidth: 60,  isLink: true },
  { field: "UnitCompanyName",       header: "Unit Company",    minWidth: 140 },
  { field: "Address1",                header: "Address",         minWidth: 160 },
  { field: "City",                    header: "City",            minWidth: 100 },
  { field: "State",                   header: "State",           minWidth: 70  },
  { field: "Zip",                     header: "ZIP",             minWidth: 80  },
];




export const PARTIAL_SUBTYPE_COLS: Record<string, ColConfig[]> = {
  phone_by_address:        PARTIAL_PHONE_COLS,
  phone_by_unit_id:        PARTIAL_PHONE_COLS,
  units_for_franchisee:    PARTIAL_UNITS_FOR_FRANCHISEE_COLS,
  contact_social:          PARTIAL_CONTACT_SOCIAL_COLS,
  contact_by_id:           PARTIAL_CONTACT_BY_ID_COLS,
  contacts_for_franchisee: PARTIAL_CONTACTS_FOR_FRANCHISEE_COLS,
  contacts_by_company:     PARTIAL_CONTACTS_BY_COMPANY_COLS,
};

export { UNIT_ADDRESS_COLS, HQ_ADDRESS_COLS, BRAND_COLS, PARTIAL_PHONE_COLS, PARTIAL_UNITS_FOR_FRANCHISEE_COLS, PARTIAL_CONTACT_SOCIAL_COLS, PARTIAL_CONTACT_BY_ID_COLS, PARTIAL_CONTACTS_FOR_FRANCHISEE_COLS, PARTIAL_CONTACTS_BY_COMPANY_COLS, PARTIAL_UPDATE_COLS };