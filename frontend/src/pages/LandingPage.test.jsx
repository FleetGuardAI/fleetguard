import React from 'react';
import { fireEvent, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { renderWithMemoryRouter } from '../utils/test-utils';
import LandingPage from './LandingPage';
import { BRAND_NAME } from '@/config/brand';

describe('LandingPage v2 English & Transparent Pricing', () => {
  it('renders sticky TopNav, live hero status pill, English headline, and Owner login route', () => {
    renderWithMemoryRouter(<LandingPage />, { initialEntries: ['/'] });

    expect(screen.getAllByText(BRAND_NAME).length).toBeGreaterThanOrEqual(2);
    expect(screen.getAllByText('How it works').length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText('Before & after')).toBeInTheDocument();
    expect(screen.getByText('Calculator')).toBeInTheDocument();
    expect(screen.getByText('Pricing')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Book demo' })).toBeInTheDocument();

    expect(screen.getByText('Live fleet intelligence · Built for Indian highways')).toBeInTheDocument();
    expect(
      screen.getByRole('heading', {
        name: 'Know what every truck burns, owes, and earns.',
      })
    ).toBeInTheDocument();

    const loginLinks = screen.getAllByRole('link', { name: /Owner login/i });
    expect(loginLinks.length).toBeGreaterThanOrEqual(1);
    loginLinks.forEach((link) => {
      expect(link).toHaveAttribute('href', '/login');
    });
  });

  it('switches HeroStage tabs (Dashboard, Live GPS, Driver app) and toggles English | हिन्दी driver mockups', () => {
    renderWithMemoryRouter(<LandingPage />, { initialEntries: ['/'] });

    const dashboardTab = screen.getByRole('tab', { name: 'Dashboard' });
    expect(dashboardTab).toHaveAttribute('aria-selected', 'true');

    fireEvent.click(screen.getByRole('tab', { name: 'Live GPS' }));
    const gpsImg = screen
      .getAllByRole('img')
      .find((img) => img.getAttribute('src') === '/mockups/dashboard-gps.png');
    expect(gpsImg).toBeTruthy();
    expect(gpsImg.className).toContain('opacity-100');

    fireEvent.click(screen.getByRole('tab', { name: 'Driver app' }));
    expect(screen.getByText('English or हिन्दी — in one tap')).toBeInTheDocument();
    expect(screen.getByText('Camera-first odometer & diesel receipt')).toBeInTheDocument();
    expect(screen.getByText('Direct owner call & highway SOS')).toBeInTheDocument();

    const enImgs = screen
      .getAllByRole('img')
      .filter((img) => img.getAttribute('src') === '/mockups/driver-app-en.png');
    const hiImgs = screen
      .getAllByRole('img')
      .filter((img) => img.getAttribute('src') === '/mockups/driver-app-hi.png');
    expect(enImgs[0].className).toContain('opacity-100');
    expect(hiImgs[0].className).toContain('opacity-0');

    const hindiButtons = screen.getAllByRole('button', { name: 'हिन्दी' });
    fireEvent.click(hindiButtons[0]);
    expect(hiImgs[0].className).toContain('opacity-100');
    expect(enImgs[0].className).toContain('opacity-0');
  });

  it('renders English Before & After section, 4-slider calculator, and live per-truck Pricing section', () => {
    renderWithMemoryRouter(<LandingPage />, { initialEntries: ['/'] });

    // Before & After comparison
    expect(
      screen.getByRole('heading', {
        name: 'Stop chasing updates. Run your fleet from one calm screen.',
      })
    ).toBeInTheDocument();
    expect(screen.getAllByText(`Without ${BRAND_NAME}`).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText(`With ${BRAND_NAME}`).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('08:00 AM')).toHaveLength(2);
    expect(screen.getAllByText('02:30 PM')).toHaveLength(2);
    expect(screen.getAllByText('10:00 PM')).toHaveLength(2);
    expect(screen.getByText('Result: ₹40,000+ monthly hidden fuel and time loss')).toBeInTheDocument();
    expect(screen.getByText('Result: 10 minutes a day—zero manual follow-ups')).toBeInTheDocument();

    // 4-slider Manual Cost Calculator
    expect(screen.getByText('~772 hours/month')).toBeInTheDocument();
    expect(screen.getByText('= ₹2,31,600 / month')).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Fleet size'), { target: { value: '200' } });
    expect(screen.getByText('~1,123 hours/month')).toBeInTheDocument();
    expect(screen.getByText('= ₹3,36,900 / month')).toBeInTheDocument();

    // Real Transparent Pricing Section (₹299 / ₹599 / ₹899 + live truck stepper)
    expect(
      screen.getByRole('heading', { name: 'Simple, transparent per-truck pricing.' })
    ).toBeInTheDocument();
    expect(screen.getByText('₹299')).toBeInTheDocument();
    expect(screen.getByText('₹599')).toBeInTheDocument();
    expect(screen.getByText('₹899')).toBeInTheDocument();
    expect(screen.getByText('₹4,485/mo')).toBeInTheDocument();
    expect(screen.getByText('₹8,985/mo')).toBeInTheDocument();
    expect(screen.getByText('₹13,485/mo')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Increase truck count' }));
    expect(screen.getByText('₹4,784/mo')).toBeInTheDocument();
    expect(screen.getByText('₹9,584/mo')).toBeInTheDocument();

    expect(screen.getByRole('link', { name: /Select Starter/i })).toHaveAttribute('href', '/plans?plan=STARTER');
    expect(screen.getByRole('link', { name: /Select Growth/i })).toHaveAttribute('href', '/plans?plan=GROWTH');
    expect(screen.getByRole('link', { name: /Select Pro/i })).toHaveAttribute('href', '/plans?plan=PRO');
    expect(screen.getByRole('link', { name: /Compare all capabilities in detail/i })).toHaveAttribute('href', '/plans');

    // Automation Bento & Onboarding
    expect(screen.getByText('Morning audio brief')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Play 8 AM brief' }));
    expect(screen.getByRole('button', { name: 'Pause brief' })).toBeInTheDocument();
    expect(screen.getByText('One-tap trip khata')).toBeInTheDocument();
    expect(screen.getByText('WhatsApp action alerts')).toBeInTheDocument();

    expect(screen.getByText(/Add your trucks/i)).toBeInTheDocument();
    expect(screen.getByText(/Drivers join via QR/i)).toBeInTheDocument();
    expect(screen.getByText(/Approve from your phone/i)).toBeInTheDocument();
  });
});
