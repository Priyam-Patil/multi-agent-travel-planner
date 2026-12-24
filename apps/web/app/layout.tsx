import type { Metadata } from 'next';
import './styles.css';
import './redesign.css';
import './polish.css';
import './results.css';
import './coastal.css';
export const metadata: Metadata = { title: 'TripMind AI | Plan smarter. Travel better.', description: 'Personalized itineraries, budgets, maps and destination research in one travel planning workspace.' };
export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) { return <html lang="en"><body>{children}</body></html>; }
