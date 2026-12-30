import { render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import Divider from '@/components/Divider';

const art = () => screen.getByAltText<HTMLImageElement>('Section Divider');

afterEach(() => {
    vi.restoreAllMocks();
});

describe('Divider', () => {
    it('uses the numbered art, zero-padded, for an index without its own', () => {
        render(<Divider index={5} />);
        expect(art().getAttribute('src')).toBe('/dividers/art-05.webp');
    });

    it('shifts the art by a share of its distance from the middle of the window', () => {
        vi.spyOn(window, 'innerHeight', 'get').mockReturnValue(800);
        // Centre of the divider at 600px, 200px below the middle of the window.
        vi.spyOn(Element.prototype, 'getBoundingClientRect').mockReturnValue(DOMRect.fromRect({ y: 500, height: 200 }));
        render(<Divider speed={0.5} />);
        expect(art().style.transform).toBe('translateY(100px)');
    });
});
