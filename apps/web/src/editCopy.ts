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
