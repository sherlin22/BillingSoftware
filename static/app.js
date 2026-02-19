function bindRow(row) {
  const select = row.querySelector('.product-select');
  const nameInput = row.querySelector('input[name="product_name"]');
  const hsInput = row.querySelector('input[name="hs_code"]');
  const unitInput = row.querySelector('input[name="unit"]');
  const rateInput = row.querySelector('input[name="rate"]');
  const removeBtn = row.querySelector('.remove-row');

  if (select) {
    select.addEventListener('change', () => {
      const option = select.options[select.selectedIndex];
      if (option && option.value) {
        nameInput.value = option.value;
        hsInput.value = option.dataset.hs || '';
        unitInput.value = option.dataset.unit || '';
        rateInput.value = option.dataset.rate || '0';
      }
    });
  }

  if (removeBtn) {
    removeBtn.addEventListener('click', () => {
      const tbody = row.parentElement;
      if (tbody.children.length > 1) {
        row.remove();
      }
    });
  }
}

const addRowBtn = document.getElementById('add-row');
const itemsTable = document.getElementById('items-table');

if (addRowBtn && itemsTable) {
  addRowBtn.addEventListener('click', () => {
    const tbody = itemsTable.querySelector('tbody');
    const clone = tbody.querySelector('tr').cloneNode(true);
    clone.querySelectorAll('input').forEach((input) => {
      if (input.name === 'unit') {
        input.value = 'KG';
      } else if (input.name === 'quantity' || input.name === 'rate') {
        input.value = '0';
      } else {
        input.value = '';
      }
    });
    const select = clone.querySelector('select.product-select');
    if (select) select.selectedIndex = 0;
    tbody.appendChild(clone);
    bindRow(clone);
  });

  itemsTable.querySelectorAll('tbody tr').forEach(bindRow);
}
