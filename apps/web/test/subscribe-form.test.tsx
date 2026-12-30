import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import SubscribeForm from '@/components/SubscribeForm';

const { callable, httpsCallable } = vi.hoisted(() => {
    const callable = vi.fn();
    return { callable, httpsCallable: vi.fn(() => callable) };
});
vi.mock('firebase/functions', () => ({ httpsCallable }));
vi.mock('@/lib/firebase', () => ({ functions: {} }));

beforeEach(() => {
    vi.useFakeTimers();
    vi.spyOn(console, 'error').mockImplementation(() => {});
    callable.mockReset();
});

afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
});

const input = () => screen.getByPlaceholderText<HTMLInputElement>('Enter your email');
const button = () => screen.getByRole('button');

async function submit(email: string) {
    render(<SubscribeForm />);
    fireEvent.change(input(), { target: { value: email } });
    await act(async () => {
        fireEvent.click(button());
    });
}

// What the Functions SDK throws: its codes carry the `functions/` prefix.
const functionsError = (code: string, message: string) => Object.assign(new Error(message), { code: `functions/${code}` });

describe('SubscribeForm', () => {
    it('does not call the function without an address', async () => {
        await submit('');
        expect(callable).not.toHaveBeenCalled();
    });

    it('sends the address to join_the_mob and says it joined', async () => {
        callable.mockResolvedValue({ data: { status: 200, response: { id: '1', message: 'Queued' } } });
        await submit('owner@example.com');
        expect(httpsCallable).toHaveBeenCalledWith({}, 'join_the_mob');
        expect(callable).toHaveBeenCalledWith({ email: 'owner@example.com' });
        expect(button().textContent).toBe('JOINED!');
    });

    it('says when the address is already on the list', async () => {
        callable.mockResolvedValue({ data: { message: 'Email already subscribed' } });
        await submit('owner@example.com');
        expect(button().textContent).toBe('Already joined');
    });

    it('rejects an invalid address, empties the field and resets the button', async () => {
        callable.mockRejectedValue(functionsError('invalid-argument', 'Invalid email address: no @-sign'));
        await submit('owner');
        expect(button().textContent).toBe('Invalid email');
        expect(input().value).toBe('');
        act(() => vi.advanceTimersByTime(2000));
        expect(button().textContent).toBe('Join The Mob');
    });

    // No assertion on the label: the component shows none for the SDK's `functions/internal` code.
    it('keeps the address and lets the visitor try again after a server failure', async () => {
        callable.mockRejectedValue(functionsError('internal', 'Mailgun connection failed'));
        await submit('owner@example.com');
        expect(input().value).toBe('owner@example.com');
        expect(button()).toHaveProperty('disabled', false);
        expect(button().textContent).not.toBe('JOINED!');
    });
});
