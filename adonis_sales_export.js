/**
 * Paste to Dev Tools console on https://bookbot.sk/.
 * Works only in EUR.
 */

(() => {
  const adonisSales = async () => {
    const adonisSalesPagination = async ({ limit, offset, phase }) => {
      const url = new URL(
        "/adonis/v1/users/current/sales",
        window.location.origin,
      );

      url.searchParams.set("offset", offset);
      url.searchParams.set("limit", limit);
      url.searchParams.set("phase", phase);

      const response = await fetch(url);

      if (!response.ok) {
        throw new Error(
          `Adonis returned status code ${response.status}: ${response.statusText}.`,
        );
      }

      return response.json();
    };

    const sales = [];
    let offset = 0;

    while (true) {
      const items = await adonisSalesPagination({
        offset,
        limit: 10,
        phase: "active",
      });

      if (!items.length) {
        break;
      }

      sales.push(...items);
      offset += 10;
    }

    offset = 0;
    while (true) {
      const items = await adonisSalesPagination({
        offset,
        limit: 10,
        phase: "done",
      });

      if (!items.length) {
        break;
      }

      sales.push(...items);
      offset += 10;
    }

    return sales;
  };

  const adonisLiabilities = async () => {
    const adonisLiabilitiesPagination = async ({ page, perPage }) => {
      const url = new URL(
        "/adonis/v1/users/current/liabilities",
        window.location.origin,
      );

      url.searchParams.set("page", page);
      url.searchParams.set("perPage", perPage);

      const response = await fetch(url);

      if (!response.ok) {
        throw new Error(
          `Adonis returned status code ${response.status}: ${response.statusText}.`,
        );
      }

      return response.json();
    };

    const liabilities = [];
    let page = 1;

    while (true) {
      const items = await adonisLiabilitiesPagination({ page, perPage: 100 });

      if (items.status !== "ok") {
        throw new Error(
          `Liabilities pagination returned status: ${items.status}`,
        );
      }

      if (!items.entries.length) {
        break;
      }

      liabilities.push(...items.entries);
      page += 1;
    }

    return liabilities;
  };

  const escapeValue = (value) => {
    if (value === null || value === undefined) return "";

    const s = String(value);
    return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };

  const generate = async () => {
    let content =
      "batch-id,batch-created-at,lead-id,book-id,book-title,book-status,is-discarded,price,earnings,is-paid,paid-at,paid-amount\n";

    const sales = await adonisSales();
    const liabilities = await adonisLiabilities();

    for (const batch of sales) {
      for (const book of batch.books) {
        const paid = liabilities.find((child) => child.bookId === book.id);

        content +=
          [
            batch.batchId,
            batch.batchCreatedAt,
            batch.leadId,
            book.id,
            book.title,
            book.status,
            book.discarded,
            book.price.currency === "EUR" ? book.price.amount : "-",
            book.earnings.currency === "EUR" ? book.earnings.amount : "-",
            !!paid,
            paid ? paid.date : "",
            paid ? paid.amountEuroCent / 100 : "",
          ]
            .map(escapeValue)
            .join(",") + "\n";
      }
    }

    const now = new Date();
    const blob = new Blob([content], { type: "text/csv;charset=utf-8," });
    const link = document.createElement("a");
    link.setAttribute("href", URL.createObjectURL(blob));
    link.setAttribute(
      "download",
      `bookbot-sales-report-${now.getFullYear()}-${now.getMonth()}-${now.getDay()}_${now.getHours()}-${now.getMinutes()}-${now.getSeconds()}.csv`,
    );
    link.click();
  };

  generate();
})();
