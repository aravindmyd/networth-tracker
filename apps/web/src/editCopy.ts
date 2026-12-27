export interface AssetAddCopy {
  intro: string;
  detailsHeading: string;
  detailsHint: string;
  acquiredHelp?: {
    summary: string;
    body: string;
  };
}

const INVESTMENT_ACQUIRED_HELP = {
  summary: 'How to set the first contribution date',
  body: 'Used for XIRR. Tracking from today? Pick today and enter the current balance as both opening contribution and current value, then add monthly contributions on the asset page. For older accounts, enter the first contribution date and total contributed instead.',
};

/** Short, category-specific guidance for the Add asset panel (no cross-category wall of text). */
export function assetAddCopy(category: string): AssetAddCopy {
  if (category === 'business') {
    return {
      intro:
        'Add a business and its opening investment. Additional capital, profit and withdrawals are tracked in its capital account.',
      detailsHeading: 'Opening capital & start date',
      detailsHint: 'The opening investment creates the first capital ledger entry.',
    };
  }
  if (category === 'stocks' || category === 'mutual_funds') {
    return {
      intro:
        'Start an investment account with an opening contribution. Optionally enter units and NAV per unit to calculate value as units × NAV.',
      detailsHeading: 'Opening contribution & valuation',
      detailsHint:
        'Log future investments, redemptions and value updates on the asset page. Units × NAV is rounded half-up to paise.',
      acquiredHelp: INVESTMENT_ACQUIRED_HELP,
    };
  }
  if (category === 'nps' || category === 'epf') {
    return {
      intro:
        'Start a retirement account with an opening contribution. Log monthly contributions, redemptions and value updates after saving.',
      detailsHeading: 'Opening contribution & dates',
      detailsHint: 'Future contributions and balance updates are managed on the asset page.',
      acquiredHelp: {
        summary: INVESTMENT_ACQUIRED_HELP.summary,
        body: 'Used for XIRR. Tracking from today? Pick today and enter the current balance as both opening contribution and current value, then add monthly contributions on the asset page. For older EPF/NPS, enter the first contribution date and total contributed instead.',
      },
    };
  }
  if (category === 'real_estate') {
    return {
      intro:
        'Add a property, its purchase costs and current valuation. Adding both area and rate per sq.ft. values it as area × rate and starts rate history.',
      detailsHeading: 'Property cost & valuation',
      detailsHint:
        'Total cost adds property price, registration and brokerage. Leave rate blank to enter a manual current value.',
    };
  }
  if (category === 'fd' || category === 'rd') {
    return {
      intro:
        'Add a deposit using its terms to preview maturity date, maturity value and today’s accrued value. Switch off terms to enter a manual value.',
      detailsHeading: 'Deposit terms & value',
      detailsHint:
        'When Calculate from deposit terms is on, the maturity date and values are derived from the terms.',
    };
  }
  if (category === 'gold' || category === 'silver') {
    return {
      intro:
        'Add a metal holding by weight and purity. Current value comes from grams × the latest metal rate for that purity.',
      detailsHeading: 'Metal holding & valuation',
      detailsHint: 'Purchase price is used for gain/loss and until a matching metal rate is available.',
    };
  }
  if (category === 'jewellery') {
    return {
      intro:
        'Add a jewellery item by metal, quality and net weight. Current value comes from live metal rates; photos can be added after saving.',
      detailsHeading: 'Jewellery details & valuation',
      detailsHint: 'Buy price is optional and used to track gain/loss against the live metal value.',
    };
  }
  if (category === 'bank') {
    return {
      intro:
        'Add a bank account with its current balance. Balance is used for both invested and current value.',
      detailsHeading: 'Account balance',
      detailsHint: 'Update the balance later by editing the asset.',
    };
  }
  if (category === 'cash') {
    return {
      intro:
        'Add cash on hand with its current balance. Balance is used for both invested and current value.',
      detailsHeading: 'Cash balance',
      detailsHint: 'Update the balance later by editing the asset.',
    };
  }
  return {
    intro: 'Record an asset with its invested amount, current value and optional purchase date.',
    detailsHeading: 'Value & dates',
    detailsHint: 'Current value can differ from invested amount to track gain or loss.',
  };
}

export interface AssetEditCopy {
  intro: string;
  detailsHeading: string;
  detailsHint: string;
}

/** Short, category-specific guidance for the Edit asset panel (no cross-category wall of text). */
export function assetEditCopy(category: string, status: string): AssetEditCopy {
  if (status === 'sold') {
    return {
      intro:
        'Sold asset: edit the name, ownership, acquired date and notes. Value and category details are locked to preserve the sale record.',
      detailsHeading: 'Value & details',
      detailsHint: 'Locked for sold assets.',
    };
  }
  if (category === 'business') {
    return {
      intro:
        'Update the business name, ownership, chart class and notes. Capital and value come from its ledger.',
      detailsHeading: 'Ledger-backed value',
      detailsHint: 'Business capital and transactions are managed in the Business workspace.',
    };
  }
  if (['stocks', 'mutual_funds', 'nps', 'epf'].includes(category)) {
    return {
      intro:
        'Update the account name, ownership, chart class and notes. Contributions, value updates and units/NAV are managed in the investment panels.',
      detailsHeading: 'Ledger-backed value',
      detailsHint:
        'Investment entries set the invested cost and current value. Use the investment panels to add, edit or remove entries.',
    };
  }
  if (category === 'real_estate') {
    return {
      intro:
        "Update the property's identity and ownership, then its cost and valuation. Cost adds property price, registration and brokerage; area × rate sets the current value when both are filled.",
      detailsHeading: 'Property cost & valuation',
      detailsHint:
        'With both Area and Current rate set, current value is calculated automatically and a dated rate entry is added when the rate changes. Leave rate blank to enter a manual current value.',
    };
  }
  if (category === 'fd' || category === 'rd') {
    return {
      intro:
        "Update the deposit's identity and ownership, then its terms. Terms calculate maturity and today's accrued value; switch off terms for a manual value.",
      detailsHeading: 'Deposit terms & value',
      detailsHint:
        'When Calculate from deposit terms is on, the maturity date and values are derived from the terms.',
    };
  }
  if (category === 'gold' || category === 'silver') {
    return {
      intro:
        "Update the holding's identity and ownership, then its weight and purity. Current value comes from weight × the latest rate for that purity.",
      detailsHeading: 'Metal holding & valuation',
      detailsHint:
        'Multiple purchase lots set grams and cost from the purchase entries on the asset overview.',
    };
  }
  if (category === 'jewellery') {
    return {
      intro:
        "Update the jewellery's identity and ownership, then its metal, quality and net weight. Current value comes from net weight × the latest rate; buy price is optional for gain/loss.",
      detailsHeading: 'Jewellery details & valuation',
      detailsHint:
        'Current value is calculated from weight, quality and live metal rates as soon as a matching rate is available.',
    };
  }
  if (category === 'bank') {
    return {
      intro: 'Update the bank account name, ownership, balance and notes.',
      detailsHeading: 'Account balance',
      detailsHint: 'Bank accounts use one current balance for both invested and current value.',
    };
  }
  if (category === 'cash') {
    return {
      intro: 'Update the cash account name, ownership, balance and notes.',
      detailsHeading: 'Cash balance',
      detailsHint: 'Cash accounts use one current balance for both invested and current value.',
    };
  }
  return {
    intro: "Update the asset's name, ownership, invested amount, current value and notes.",
    detailsHeading: 'Value & dates',
    detailsHint: 'Current value can differ from invested amount to track gain or loss.',
  };
}

export interface LoanEditCopy {
  intro: string;
  lockedNote: string | null;
}

/** Short guidance for the Edit loan panel. */
export function loanEditCopy(canEditTerms: boolean): LoanEditCopy {
  if (canEditTerms) {
    return {
      intro:
        'Update the loan name, type, lender and owner, or correct its terms before the first payment.',
      lockedNote: null,
    };
  }
  return {
    intro:
      'Update the loan name, type, lender and owner. Loan terms are locked after payments are recorded or once the loan is closed.',
    lockedNote:
      'Principal, rate, dates, tenure, EMI and EMIs already paid are locked because payments have been recorded (or the loan is closed). To change the structure, close and re-add the loan.',
  };
}
