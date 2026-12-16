'use strict';

{
    const language = document.querySelector('#membershipLanguage');
    const languageToggle = language.querySelector('summary');
    const choices = [...language.querySelectorAll('button[value]')];
    const languageError = document.querySelector('#membershipLanguageError');
    const themeButton = document.querySelector('#membershipTheme');
    const heading = document.querySelector('#membership-title');
    const themes = ['light', 'dusk', 'dark'];
    let localeRequest = 0;

    function describeControl(control, label) {
        control.title = label;
        control.setAttribute('aria-label', label);
    }

    function updateThemeLabel() {
        if (!i18nReady) return;
        const theme = document.documentElement.dataset.theme || 'light';
        describeControl(themeButton, `${i18nText('global.theme_title')}: ${i18nText('global.theme_' + theme)}`);
    }

    function renderLocale(code) {
        for (const node of document.querySelectorAll('[data-membership-label]')) {
            node.textContent = i18nText(node.dataset.membershipLabel);
        }
        const currency = new Intl.NumberFormat(code, {
            style: 'currency', currency: 'USD', currencyDisplay: code === 'en' ? 'symbol' : 'code',
        });
        for (const amount of document.querySelectorAll('[data-membership-cents]')) {
            const display = currency.format(Number(amount.dataset.membershipCents) / 100);
            amount.textContent = code === 'en' ? 'US' + display : display;
        }
        const date = new Intl.DateTimeFormat(code, {dateStyle: 'medium', timeStyle: 'short', timeZone: 'UTC'});
        for (const time of document.querySelectorAll('time[datetime]')) {
            time.textContent = date.format(new Date(time.dateTime)) + ' UTC';
        }
        const number = new Intl.NumberFormat(code);
        for (const count of document.querySelectorAll('[data-membership-number]')) {
            count.textContent = number.format(Number(count.dataset.membershipNumber));
        }
        document.title = heading.textContent + ' · Breadmaker';
        describeControl(languageToggle, i18nText('settings.language.modal_title'));
        updateThemeLabel();
        for (const choice of choices) {
            choice.setAttribute('aria-current', String(choice.value === code));
        }
    }

    async function useLanguage(code, choice) {
        const request = ++localeRequest;
        languageError.hidden = true;
        try {
            const payload = await fetchLocalePayload(code);
            if (request !== localeRequest) return;
            installLocalePayload(payload);
            renderLocale(payload.code);
            if (choice) {
                const keepFocus = language.contains(document.activeElement);
                language.open = false;
                if (keepFocus) languageToggle.focus();
            }
        } catch {
            if (request === localeRequest) languageError.hidden = false;
        }
    }

    for (const choice of choices) {
        choice.addEventListener('click', () => useLanguage(choice.value, choice));
    }
    language.addEventListener('keydown', event => {
        if (event.key === 'Escape' && language.open) {
            language.open = false;
            languageToggle.focus();
        }
    });
    themeButton.addEventListener('click', () => {
        const current = document.documentElement.dataset.theme || 'light';
        const next = themes[(themes.indexOf(current) + 1) % themes.length];
        document.documentElement.dataset.theme = next;
        try { localStorage.setItem('breadmaker-theme', next); } catch {}
        updateThemeLabel();
    });

    const logout = document.querySelector('#membershipLogout');
    const logoutError = document.querySelector('#membershipLogoutError');
    logout.addEventListener('click', async () => {
        logout.disabled = true;
        logoutError.hidden = true;
        try {
            const response = await fetch('/api/auth/logout', {method: 'POST', credentials: 'same-origin'});
            if (!response.ok || !(await response.json()).ok) throw new Error('Logout failed');
            location.replace('/auth/login');
        } catch {
            logout.disabled = false;
            logoutError.hidden = false;
        }
    });

    let savedLanguage;
    try { savedLanguage = localStorage.getItem(I18N_STORAGE_KEY); } catch {}
    useLanguage(choices.some(choice => choice.value === savedLanguage) ? savedLanguage : 'en');
}
