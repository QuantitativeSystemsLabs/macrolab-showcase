# Synthetic calendar page

`synthetic.html` is built by hand to the structure of the Forex Factory calendar page as probed on
25 November 2026 (decision 109): two identical `window.calendarComponentStates[1] = { days: [...] }` blocks and a
"Weekly Export" link. Every title, value and id is invented; it holds no Forex Factory content (decision 58). It is
encoded in ISO-8859-1 (one title has "é", byte 0xE9) to test the declared-charset decoding (decision 110(4)).
