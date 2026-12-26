// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import Feedback from './Feedback';

const click = (el) => act(async () => { fireEvent.click(el); });

afterEach(cleanup);

describe('Feedback (#109)', () => {
  it('sends a thumbs up and says thanks', async () => {
    const onGive = vi.fn().mockResolvedValue({});
    render(<Feedback label="Truth Coffee" onGive={onGive} onWithdraw={vi.fn()} />);
    await click(screen.getByRole('button', { name: 'Good: Truth Coffee' }));
    expect(onGive).toHaveBeenCalledWith('up');
    expect((await screen.findByRole('status')).textContent).toContain('Thanks!');
  });

  it('asks why on a thumbs down and sends the reasons and note', async () => {
    const onGive = vi.fn().mockResolvedValue({});
    render(<Feedback label="Truth Coffee" onGive={onGive} onWithdraw={vi.fn()} />);
    await click(screen.getByRole('button', { name: 'Not good: Truth Coffee' }));
    expect(onGive).not.toHaveBeenCalled();
    await click(screen.getByRole('button', { name: 'Felt unsafe' }));
    await click(screen.getByRole('button', { name: 'Too far' }));
    fireEvent.change(screen.getByPlaceholderText('Anything else? (optional)'), { target: { value: 'Dark street' } });
    await click(screen.getByRole('button', { name: 'Send feedback' }));
    expect(onGive).toHaveBeenCalledWith('down', ['unsafe', 'too_far'], 'Dark street');
    expect((await screen.findByRole('status')).textContent).toContain('Our team has been told');
  });

  it('takes a thumbs up back when pressed again', async () => {
    const onWithdraw = vi.fn().mockResolvedValue(undefined);
    render(<Feedback label="this plan" whole saved={{ plan_version_id: 'p', rating: 'up', reasons: [], updated_at: '' }}
      onGive={vi.fn()} onWithdraw={onWithdraw} />);
    expect(screen.getByText('How is this plan?')).toBeTruthy();
    await click(screen.getByRole('button', { name: 'Good: this plan' }));
    expect(onWithdraw).toHaveBeenCalled();
  });

  it('shows an error when sending fails', async () => {
    const onGive = vi.fn().mockRejectedValue(new Error('Too many requests'));
    render(<Feedback label="Truth Coffee" onGive={onGive} onWithdraw={vi.fn()} />);
    await click(screen.getByRole('button', { name: 'Good: Truth Coffee' }));
    expect((await screen.findByRole('alert')).textContent).toContain('Too many requests');
  });
});
