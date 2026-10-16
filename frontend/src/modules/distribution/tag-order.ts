// Shared by tag cards, selectors, and the merchant-rule table.
export function compareTagNames(locale: string) {
    return new Intl.Collator(locale, {numeric: true, sensitivity: "base"}).compare;
}
